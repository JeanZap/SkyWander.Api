"""Multi-star alignment against a simulated mount whose true pointing has known errors."""

import math
from dataclasses import dataclass, field

import pytest
from helpers.rig import SITE, Rig, build_rig

from skywander.application.status import MountState
from skywander.application.tracker import nearest_turn
from skywander.astro.site import Site
from skywander.config import StartupMode
from skywander.domain.coordinates import AxisAngles, EquatorialCoordinate, HourAngleCoordinate
from skywander.domain.errors import InvalidRequest
from skywander.domain.geometry import GemGeometry
from skywander.domain.pier import PierSide
from skywander.domain.pointing_model import ModelTerms, PointingModel
from skywander.persistence.store import MemoryModelStore

TRUE_TERMS = ModelTerms(ih=200, id=-150, pz=600, pa=-400, do=120)
STARS = [(-45.0, -30.0), (-20.0, 10.0), (-60.0, -60.0), (30.0, -40.0), (50.0, 0.0), (15.0, -70.0)]
CHECK_STAR = (-35.0, -10.0)


@dataclass
class TrueMount:
    """The real sky pointing of the simulated axes: `axes + offset` through the true model.

    A sync rewrites the axis counters without moving the telescope; `offset` records how far
    the counters moved so the simulated sky stays where the telescope physically points.
    """

    terms: ModelTerms
    offset: list[float] = field(default_factory=lambda: [0.0, 0.0])

    @property
    def geometry(self) -> GemGeometry:
        return GemGeometry(SITE.latitude, model=PointingModel(self.terms, SITE.latitude))

    def axes(self, rig: Rig) -> AxisAngles:
        return AxisAngles(rig.axis1.angle, rig.axis2.angle)

    def remember_sync(self, before: AxisAngles, after: AxisAngles) -> None:
        self.offset[0] += before.axis1 - after.axis1
        self.offset[1] += before.axis2 - after.axis2

    def pointing(self, rig: Rig, side: PierSide) -> HourAngleCoordinate:
        axes = self.axes(rig)
        physical = AxisAngles(axes.axis1 + self.offset[0], axes.axis2 + self.offset[1])
        return self.geometry.from_axes(physical, last_side=side)[0]


def center_on(rig: Rig, target: EquatorialCoordinate, mount: TrueMount) -> None:
    """The user centres `target` with the hand controller."""
    observed = rig.astrometry.icrs_to_observed(target, rig.clock.utc())
    side = rig.service.status().pier_side
    axes = mount.geometry.to_axes(HourAngleCoordinate(observed.ha, observed.dec), side)
    axis1 = nearest_turn(axes.axis1 - mount.offset[0], rig.axis1.angle)
    rig.axis1.set_angle(axis1)
    rig.axis2.set_angle(axes.axis2 - mount.offset[1])


def not_slewing(rig: Rig) -> bool:
    return rig.service.status().state is not MountState.SLEWING


def goto(rig: Rig, target: EquatorialCoordinate) -> None:
    rig.service.goto(target)
    rig.run_until(lambda: not_slewing(rig), timeout=300)


def add_star(rig: Rig, mount: TrueMount, target: EquatorialCoordinate | None = None) -> None:
    before = mount.axes(rig)
    rig.service.align_add_star(target)
    mount.remember_sync(before, mount.axes(rig))


def error_arcsec(rig: Rig, mount: TrueMount, target: EquatorialCoordinate) -> float:
    side = rig.service.status().pier_side
    real = mount.pointing(rig, side)
    wanted = rig.astrometry.icrs_to_observed(target, rig.clock.utc())
    dha = (real.ha - wanted.ha + 180.0) % 360.0 - 180.0
    ddec = real.dec - wanted.dec
    return math.hypot(dha * math.cos(math.radians(wanted.dec)), ddec) * 3600.0


def align(rig: Rig, mount: TrueMount) -> None:
    rig.service.reset_at_home()
    rig.service.align_start(len(STARS))
    for ha, dec in STARS:
        target = rig.sky(ha, dec)
        goto(rig, target)
        center_on(rig, target, mount)
        add_star(rig, mount)


def test_six_star_alignment_fits_and_corrects_goto(rig: Rig) -> None:
    mount = TrueMount(TRUE_TERMS)
    align(rig, mount)

    alignment = rig.service.status().alignment
    assert not alignment.active
    assert alignment.model_active
    assert alignment.rms_arcsec is not None and alignment.rms_arcsec < 5

    target = rig.sky(*CHECK_STAR)
    goto(rig, target)
    assert error_arcsec(rig, mount, target) < 20


def test_uncorrected_goto_misses_by_arcminutes(rig: Rig) -> None:
    """Sanity check of the simulation: without a model the true errors are large."""
    mount = TrueMount(TRUE_TERMS)
    rig.service.reset_at_home()
    target = rig.sky(*CHECK_STAR)
    goto(rig, target)
    assert error_arcsec(rig, mount, target) > 300


@pytest.mark.parametrize("stars", [1, 10])
def test_align_start_needs_two_to_nine_stars(rig: Rig, stars: int) -> None:
    rig.service.reset_at_home()
    with pytest.raises(InvalidRequest):
        rig.service.align_start(stars)


def test_add_star_without_goto_is_rejected(rig: Rig) -> None:
    rig.service.reset_at_home()
    rig.service.align_start(3)
    with pytest.raises(InvalidRequest):
        rig.service.align_add_star()


def test_add_star_without_session_is_rejected(rig: Rig) -> None:
    rig.service.reset_at_home()
    goto(rig, rig.sky(-30, -30))
    with pytest.raises(InvalidRequest):
        rig.service.align_add_star()


def test_sync_during_session_records_stars_and_only_the_first_moves(rig: Rig) -> None:
    rig.service.reset_at_home()
    rig.service.align_start(3)
    first = rig.sky(-30, -30)
    goto(rig, first)
    rig.axis1.set_angle(rig.axis1.angle + 0.5)  # the user centres the star
    rig.service.sync(first)
    alignment = rig.service.status().alignment
    assert alignment.active
    assert alignment.stars_recorded == 1
    assert rig.service.status().icrs.ra == pytest.approx(first.ra, abs=1 / 3600)

    second = rig.sky(-50, -10)
    goto(rig, second)
    rig.axis1.set_angle(rig.axis1.angle + 0.5)
    axes = rig.service.status().axes
    rig.service.sync(second)
    assert rig.service.status().alignment.stars_recorded == 2
    assert rig.service.status().axes == axes


def test_model_persists_across_restart() -> None:
    store = MemoryModelStore()
    rig = build_rig(model_store=store)
    align(rig, TrueMount(TRUE_TERMS))
    assert store.load() == rig.service.status().alignment.terms

    restarted = build_rig(model_store=store)
    restarted.service.startup(StartupMode.ASSUME_HOME)
    alignment = restarted.service.status().alignment
    assert alignment.model_active
    assert alignment.terms == store.load()
    assert restarted.service.geometry.model is not None


def test_align_clear_removes_model_and_saves_none(rig: Rig) -> None:
    align(rig, TrueMount(TRUE_TERMS))
    rig.service.align_clear()
    alignment = rig.service.status().alignment
    assert not alignment.model_active
    assert alignment.terms == ModelTerms()
    assert rig.model_store.load() is None
    assert rig.service.geometry.model is None


def test_align_start_clears_active_model_but_keeps_saved_terms(rig: Rig) -> None:
    align(rig, TrueMount(TRUE_TERMS))
    saved = rig.model_store.load()
    rig.service.align_start(3)
    alignment = rig.service.status().alignment
    assert alignment.active
    assert alignment.stars_recorded == 0
    assert alignment.stars_expected == 3
    assert not alignment.model_active
    assert rig.model_store.load() == saved


def test_set_site_keeps_model_terms(rig: Rig) -> None:
    align(rig, TrueMount(TRUE_TERMS))
    terms = rig.service.status().alignment.terms
    rig.service.set_site(Site(latitude=-21.0, longitude=SITE.longitude))
    model = rig.service.geometry.model
    assert model is not None
    assert model.terms == terms
    assert model.latitude == -21.0


def test_failed_fit_keeps_session_and_saved_model(rig: Rig) -> None:
    rig.model_store.save(TRUE_TERMS)
    rig.service.reset_at_home()
    rig.service.align_start(2)
    target = rig.sky(-30, -30)
    goto(rig, target)
    rig.service.align_add_star()
    with pytest.raises(InvalidRequest):
        rig.service.align_add_star()  # the same star twice cannot constrain the model
    alignment = rig.service.status().alignment
    assert alignment.active
    assert alignment.stars_recorded == 2
    assert not alignment.model_active
    assert rig.model_store.load() == TRUE_TERMS
