"""A stand-in for MountService that records what adapters ask for."""

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, cast

from skywander.application.service import MountService
from skywander.application.status import (
    AlignmentStatus,
    AxisId,
    GuideDirection,
    MountState,
    MountStatus,
    PositionTrust,
    TrackingRate,
)
from skywander.astro.astrometry import ObservedPosition
from skywander.astro.site import Site
from skywander.domain.coordinates import AxisAngles, EquatorialCoordinate
from skywander.domain.errors import MountError
from skywander.domain.pier import PierSide
from skywander.domain.pointing_model import ModelTerms


def default_status() -> MountStatus:
    return MountStatus(
        utc=datetime(2026, 12, 2, 23, 0, tzinfo=UTC),
        state=MountState.TRACKING,
        trust=PositionTrust.TRUSTED,
        tracking=True,
        tracking_rate=TrackingRate.SIDEREAL,
        pier_side=PierSide.WEST,
        axes=AxisAngles(150.0, -150.0),
        observed=ObservedPosition(ha=-30.0, dec=-30.0, alt=50.0, az=100.0),
        icrs=EquatorialCoordinate(ra=187.5, dec=-30.5),
        jnow=EquatorialCoordinate(ra=187.8, dec=-30.6),
        sidereal_time=157.5,
        at_home=False,
        at_park=False,
        slewing=False,
        pulse_guiding=False,
        last_error=None,
        alignment=AlignmentStatus(False, 0, 0, False, None, ModelTerms()),
    )


@dataclass
class FakeMount:
    calls: list[tuple[str, tuple[Any, ...]]] = field(default_factory=list)
    current: MountStatus = field(default_factory=default_status)
    site: Site = field(default_factory=lambda: Site(latitude=-20.3367, longitude=-40.3351))
    fail_with: MountError | None = None
    guide_rate_deg_s: float = 0.5 * 15.041067 / 3600
    max_rate_deg_s: float = 3.0

    def as_service(self) -> MountService:
        return cast(MountService, self)

    def status(self) -> MountStatus:
        return self.current

    def update(self, **changes: Any) -> None:
        self.current = replace(self.current, **changes)

    def _record(self, name: str, *args: Any) -> None:
        self.calls.append((name, args))
        if self.fail_with is not None:
            raise self.fail_with

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    def goto(self, target: EquatorialCoordinate, preference: Any = None) -> None:
        self._record("goto", target)

    def goto_jnow(self, target: EquatorialCoordinate) -> None:
        self._record("goto_jnow", target)

    def sync(self, target: EquatorialCoordinate) -> None:
        self._record("sync", target)

    def sync_jnow(self, target: EquatorialCoordinate) -> None:
        self._record("sync_jnow", target)

    def abort(self) -> None:
        self._record("abort")

    def park(self) -> None:
        self._record("park")

    def unpark(self) -> None:
        self._record("unpark")

    def set_park(self) -> None:
        self._record("set_park")

    def goto_home(self) -> None:
        self._record("goto_home")

    def reset_at_home(self) -> None:
        self._record("reset_at_home")

    def set_tracking(self, enabled: bool) -> None:
        self._record("set_tracking", enabled)

    def set_tracking_rate(self, rate: TrackingRate) -> None:
        self._record("set_tracking_rate", rate)

    def move_axis(self, axis: AxisId, rate: float) -> None:
        self._record("move_axis", axis, rate)

    def move_direction(self, direction: GuideDirection, rate: float) -> None:
        self._record("move_direction", direction, rate)

    def pulse_guide(self, direction: GuideDirection, duration_ms: int) -> None:
        self._record("pulse_guide", direction, duration_ms)

    def destination_side(self, target: EquatorialCoordinate) -> PierSide:
        return PierSide.EAST

    def align_start(self, stars: int) -> None:
        self._record("align_start", stars)

    def align_add_star(self, target: EquatorialCoordinate | None = None) -> None:
        self._record("align_add_star", *([target] if target is not None else []))

    def align_clear(self) -> None:
        self._record("align_clear")

    def set_site(self, site: Site) -> None:
        self._record("set_site", site)
        self.site = site
