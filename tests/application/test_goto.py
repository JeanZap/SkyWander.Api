import pytest
from helpers.rig import Rig, build_rig

from skywander.application.status import MountState, PositionTrust
from skywander.config import MountConfig
from skywander.domain.angles import angular_distance
from skywander.domain.coordinates import EquatorialCoordinate
from skywander.domain.errors import Busy, NotTrusted, OutsideLimits
from skywander.domain.limits import MountLimits
from skywander.domain.pier import PierSide, axes_distance


def separation_arcsec(a: EquatorialCoordinate, b: EquatorialCoordinate) -> float:
    return max(abs(angular_distance(a.ra, b.ra)), abs(a.dec - b.dec)) * 3600


def not_slewing(rig: Rig) -> bool:
    return rig.service.status().state is not MountState.SLEWING


def test_goto_requires_trusted_position(rig: Rig) -> None:
    with pytest.raises(NotTrusted):
        rig.service.goto(rig.sky(ha=-30, dec=-30))


def test_reset_at_home_trusts_home_position(rig: Rig) -> None:
    rig.service.reset_at_home()
    status = rig.service.status()
    assert status.trust is PositionTrust.TRUSTED
    assert status.at_home
    assert status.axes.axis1 == pytest.approx(90)
    assert status.axes.axis2 == pytest.approx(-90)


def test_goto_from_home_to_east_sky_lands_west_and_tracks(rig: Rig) -> None:
    rig.service.reset_at_home()
    target = rig.sky(ha=-30, dec=-30)
    rig.service.goto(target)
    assert rig.service.status().state is MountState.SLEWING
    rig.run_until(lambda: not_slewing(rig), timeout=120)
    status = rig.service.status()
    assert status.state is MountState.TRACKING
    assert status.pier_side is PierSide.WEST
    assert separation_arcsec(status.icrs, target) < 30
    rig.run(60)
    assert separation_arcsec(rig.service.status().icrs, target) < 30


def test_goto_below_horizon_is_rejected_without_motion(rig: Rig) -> None:
    rig.service.reset_at_home()
    with pytest.raises(OutsideLimits):
        rig.service.goto(rig.sky(ha=0, dec=80))
    rig.run(1)
    assert rig.service.status().at_home


def test_pier_flip_passes_through_home(rig: Rig) -> None:
    rig.service.reset_at_home()
    rig.service.goto(rig.sky(ha=30, dec=-30))
    rig.run_until(lambda: not_slewing(rig), timeout=120)
    assert rig.service.status().pier_side is PierSide.EAST

    rig.service.goto(rig.sky(ha=-40, dec=-30))
    closest = 999.0
    for _ in range(1500):
        rig.run(0.1)
        closest = min(closest, axes_distance(rig.service.status().axes, rig.service.home_axes))
        if not_slewing(rig):
            break
    assert closest < 0.5
    assert rig.service.status().pier_side is PierSide.WEST


def test_new_goto_while_slewing_aborts_and_reports_busy(rig: Rig) -> None:
    rig.service.reset_at_home()
    rig.service.goto(rig.sky(ha=-60, dec=-30))
    rig.run(1)
    with pytest.raises(Busy):
        rig.service.goto(rig.sky(ha=-30, dec=-30))
    rig.run_until(lambda: not_slewing(rig), timeout=5)


def test_abort_stops_quickly_and_keeps_tracking_state(rig: Rig) -> None:
    rig.service.reset_at_home()
    rig.service.goto(rig.sky(ha=30, dec=-30))
    rig.run_until(lambda: not_slewing(rig), timeout=120)
    rig.service.goto(rig.sky(ha=-60, dec=-20))
    rig.run(3)
    rig.service.abort()
    rig.run(3)
    status = rig.service.status()
    assert status.state is MountState.TRACKING
    assert abs(rig.axis1.rate) < 0.01
    assert abs(rig.axis2.rate) < 0.01


def test_tracking_into_meridian_limit_stops(rig: Rig) -> None:
    rig = build_rig(limits=MountLimits(meridian_west=0.5))
    rig.service.reset_at_home()
    rig.service.goto(rig.sky(ha=-1, dec=-30))
    rig.run_until(lambda: not_slewing(rig), timeout=120)
    assert rig.service.status().pier_side is PierSide.WEST
    rig.run(8 * 60, period=1.0)
    status = rig.service.status()
    assert not status.tracking
    assert status.last_error == "past meridian limit (west)"


def test_auto_meridian_flip_moves_to_east_side(rig: Rig) -> None:
    rig = build_rig(
        config=MountConfig(auto_meridian_flip=True), limits=MountLimits(meridian_west=0.5)
    )
    rig.service.reset_at_home()
    rig.service.goto(rig.sky(ha=-1, dec=-30))
    rig.run_until(lambda: not_slewing(rig), timeout=120)
    rig.run(8 * 60, period=1.0)
    rig.run_until(lambda: not_slewing(rig), timeout=120)
    status = rig.service.status()
    assert status.pier_side is PierSide.EAST
    assert status.tracking


def test_destination_side_matches_goto_choice(rig: Rig) -> None:
    rig.service.reset_at_home()
    assert rig.service.destination_side(rig.sky(ha=-30, dec=-30)) is PierSide.WEST
    assert rig.service.destination_side(rig.sky(ha=30, dec=-30)) is PierSide.EAST
