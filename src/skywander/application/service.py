"""MountService: the single owner of the mount. Every adapter goes through it.

Public methods are synchronous and never block: they validate, change intent and return.
Motion happens in `tick()`, which `run()` calls about ten times a second.
"""

import asyncio
import logging
from dataclasses import dataclass

from skywander.application.motion_rates import direction_to_axis_rates
from skywander.application.status import (
    SIDEREAL_ARCSEC_PER_SECOND,
    AxisId,
    GuideDirection,
    MountState,
    MountStatus,
    PositionTrust,
    TrackingRate,
)
from skywander.application.tracker import Tracker
from skywander.astro.astrometry import Astrometry, ObservedPosition
from skywander.astro.clock import Clock
from skywander.astro.site import Site
from skywander.config import MountConfig
from skywander.domain.angles import normalize_360
from skywander.domain.coordinates import AxisAngles, EquatorialCoordinate, HourAngleCoordinate
from skywander.domain.errors import NotTrusted, OutsideLimits, Parked
from skywander.domain.geometry import GemGeometry
from skywander.domain.limits import LimitPolicy
from skywander.domain.pier import PierSide, PierSideSelector
from skywander.motion.axis import Axis
from skywander.persistence.store import StateStore

log = logging.getLogger(__name__)

TICK_SECONDS = 0.1
HOME_TOLERANCE_DEG = 0.01
SETTLED_RATE_DEG_S = 0.001


@dataclass(frozen=True)
class _Pointing:
    axes: AxisAngles
    position: HourAngleCoordinate
    side: PierSide


@dataclass
class _GuidePulse:
    direction: GuideDirection
    until: float


class MountService:
    def __init__(
        self,
        axis1: Axis,
        axis2: Axis,
        astrometry: Astrometry,
        clock: Clock,
        limits: LimitPolicy,
        store: StateStore,
        config: MountConfig,
    ) -> None:
        self._axes = (axis1, axis2)
        self._astrometry = astrometry
        self._clock = clock
        self._limits = limits
        self._store = store
        self._config = config
        self._selector = PierSideSelector()
        self._tracker = Tracker(astrometry, limits.geometry)

        self._trust = PositionTrust.UNKNOWN
        self._pier_side = PierSide.EAST
        self._parked = False
        self._tracking = False
        self._tracking_rate = TrackingRate.SIDEREAL
        self._target: EquatorialCoordinate | None = None
        self._settling = False  # re-anchor the target until manual motion has decelerated
        self._manual_rates = [0.0, 0.0]
        self._guides: dict[bool, _GuidePulse] = {}  # keyed by "is declination"
        self._last_error: str | None = None
        self._last_tick = clock.monotonic()
        self._wake = asyncio.Event()

    # ------------------------------------------------------------------ queries

    @property
    def config(self) -> MountConfig:
        return self._config

    @property
    def site(self) -> Site:
        return self._astrometry.site

    @property
    def geometry(self) -> GemGeometry:
        return self._limits.geometry

    @property
    def guide_rate_deg_s(self) -> float:
        return self._config.guide_rate_sidereal * SIDEREAL_ARCSEC_PER_SECOND / 3600.0

    @property
    def max_rate_deg_s(self) -> float:
        return min(axis.max_rate for axis in self._axes)

    @property
    def home_axes(self) -> AxisAngles:
        return self._config.home_axes or AxisAngles(90.0, self.geometry.pole)

    def _pointing(self) -> _Pointing:
        axes = AxisAngles(self._axes[0].angle, self._axes[1].angle)
        position, side = self.geometry.from_axes(axes, last_side=self._pier_side)
        self._pier_side = side
        return _Pointing(axes, position, side)

    def _current_icrs(self, pointing: _Pointing) -> EquatorialCoordinate:
        return self._astrometry.observed_to_icrs(pointing.position, self._clock.utc())

    def _is_at(self, axes: AxisAngles, reference: AxisAngles) -> bool:
        return (
            abs(axes.axis1 - reference.axis1) < HOME_TOLERANCE_DEG
            and abs(axes.axis2 - reference.axis2) < HOME_TOLERANCE_DEG
        )

    def _state(self) -> MountState:
        if self._parked:
            return MountState.PARKED
        return MountState.TRACKING if self._tracking else MountState.IDLE

    def status(self) -> MountStatus:
        pointing = self._pointing()
        now = self._clock.utc()
        horizontal = self.geometry.horizontal(pointing.position)
        icrs = self._current_icrs(pointing)
        moving = any(axis.is_moving for axis in self._axes)
        state = self._state()
        return MountStatus(
            utc=now,
            state=state,
            trust=self._trust,
            tracking=self._tracking,
            tracking_rate=self._tracking_rate,
            pier_side=pointing.side,
            axes=pointing.axes,
            observed=ObservedPosition(
                pointing.position.ha, pointing.position.dec, horizontal.alt, horizontal.az
            ),
            icrs=icrs,
            jnow=self._astrometry.icrs_to_jnow(icrs, now),
            sidereal_time=self._astrometry.local_sidereal_time(now),
            at_home=self._is_at(pointing.axes, self.home_axes) and not moving,
            at_park=self._parked,
            slewing=state is MountState.SLEWING
            or (any(self._manual_rates) and moving),
            pulse_guiding=bool(self._guides),
            last_error=self._last_error,
        )

    # ------------------------------------------------------------------ guards

    def _require_unparked(self) -> None:
        if self._parked:
            raise Parked()

    def _require_trusted(self) -> None:
        if self._trust is not PositionTrust.TRUSTED:
            raise NotTrusted()

    def _require_idle(self, activity: str) -> None:
        del activity

    # ------------------------------------------------------------------ commands

    def sync(self, target: EquatorialCoordinate) -> None:
        """Declare that the mount points at `target` (ICRS). Establishes position trust."""
        self._require_unparked()
        self._require_idle("sync")
        if abs(target.dec) > self._config.sync_pole_limit:
            raise OutsideLimits("sync too close to the celestial pole")
        pointing = self._pointing()
        observed = self._astrometry.icrs_to_observed(target, self._clock.utc())
        position = HourAngleCoordinate(observed.ha, observed.dec)
        reachable = self._limits.reachable_axes(position, pointing.axes.axis1)
        at_home = self._is_at(pointing.axes, self.home_axes)
        side = self._selector.select(
            reachable,
            pointing.axes,
            pointing.side,
            self._config.pier_side_preference,
            at_home=at_home,
            target_ha=position.ha,
            allow_closer_side=False,
        )
        axes = reachable[side]
        self._axes[0].set_angle(axes.axis1)
        self._axes[1].set_angle(axes.axis2)
        self._pier_side = side
        self._trust = PositionTrust.TRUSTED
        self._last_error = None
        if at_home:
            self._tracking = True  # OnStepX: a sync from home starts tracking
        if self._tracking:
            self._target = target
        log.info("synced to RA %.4f Dec %.4f on %s side", target.ra, target.dec, side.value)

    def sync_jnow(self, target: EquatorialCoordinate) -> None:
        self.sync(self._astrometry.jnow_to_icrs(target, self._clock.utc()))

    def set_tracking(self, enabled: bool) -> None:
        if enabled:
            self._require_unparked()
            self._require_trusted()
            self._target = self._current_icrs(self._pointing())
        else:
            self._target = None
        self._tracking = enabled
        self._apply_rates()

    def set_tracking_rate(self, rate: TrackingRate) -> None:
        self._tracking_rate = rate

    def move_axis(self, axis: AxisId, rate_deg_s: float) -> None:
        """Move one axis at `rate_deg_s` on top of tracking; 0 stops it."""
        self._require_unparked()
        if abs(rate_deg_s) > self.max_rate_deg_s:
            raise OutsideLimits(f"rate above {self.max_rate_deg_s} deg/s")
        self._manual_rates[axis.value - 1] = rate_deg_s
        self._apply_rates()

    def move_direction(self, direction: GuideDirection, rate_deg_s: float) -> None:
        """Move toward a sky direction (LX200/INDI style); a rate of 0 stops that axis."""
        rates = direction_to_axis_rates(direction, rate_deg_s, self._pointing().side)
        axis = AxisId.SECONDARY if direction.is_declination else AxisId.PRIMARY
        self.move_axis(axis, rates[axis.value - 1])

    def pulse_guide(self, direction: GuideDirection, duration_ms: int) -> None:
        self._require_unparked()
        if duration_ms <= 0:
            return
        until = self._clock.monotonic() + duration_ms / 1000.0
        self._guides[direction.is_declination] = _GuidePulse(direction, until)
        self._apply_rates()
        self._wake.set()

    def abort(self) -> None:
        """Stop every commanded motion. Tracking keeps its state (ASCOM AbortSlew)."""
        self._manual_rates = [0.0, 0.0]
        self._guides.clear()
        if self._tracking:
            self._target = None  # re-anchored on the next tick
        self._apply_rates()

    def set_site(self, site: Site) -> None:
        self._astrometry.set_site(site)
        geometry = GemGeometry(site.latitude)
        self._limits = LimitPolicy(self._limits.limits, geometry)
        self._tracker = Tracker(self._astrometry, geometry)

    # ------------------------------------------------------------------ control loop

    def _expire_guides(self, now: float) -> None:
        for key in [k for k, pulse in self._guides.items() if pulse.until <= now]:
            del self._guides[key]

    def _offset_rates(self, side: PierSide) -> tuple[float, float]:
        rate1, rate2 = self._manual_rates
        for pulse in self._guides.values():
            g1, g2 = direction_to_axis_rates(pulse.direction, self.guide_rate_deg_s, side)
            rate1, rate2 = rate1 + g1, rate2 + g2
        return rate1, rate2

    def _apply_rates(self) -> None:
        if self._parked:
            return
        pointing = self._pointing()
        offset1, offset2 = self._offset_rates(pointing.side)
        track1 = track2 = 0.0
        moving_freely = bool(offset1 or offset2)
        if moving_freely:
            self._settling = True
        if self._tracking:
            if self._target is None or self._settling:
                self._target = self._current_icrs(pointing)
            track1, track2 = self._tracker.rates(
                self._target, pointing.side, pointing.axes, self._clock.utc()
            )
        if self._settling and not moving_freely:
            self._settling = any(
                abs(axis.rate - track) > SETTLED_RATE_DEG_S
                for axis, track in zip(self._axes, (track1, track2), strict=True)
            )
        for axis, rate in zip(self._axes, (track1 + offset1, track2 + offset2), strict=True):
            axis.set_rate(max(-axis.max_rate, min(axis.max_rate, rate)))

    def _drift_target(self, elapsed: float) -> None:
        drift = self._tracking_rate.ra_drift_arcsec_per_second
        if self._target is not None and drift:
            self._target = EquatorialCoordinate(
                normalize_360(self._target.ra + drift * elapsed / 3600.0), self._target.dec
            )

    def tick(self) -> None:
        now = self._clock.monotonic()
        elapsed, self._last_tick = now - self._last_tick, now
        self._expire_guides(now)
        self._drift_target(elapsed)
        self._apply_rates()

    def _seconds_to_next_event(self) -> float:
        now = self._clock.monotonic()
        upcoming = [pulse.until - now for pulse in self._guides.values()]
        return max(0.001, min([TICK_SECONDS, *upcoming]))

    async def run(self) -> None:
        """Drive `tick()` until cancelled; wakes early to end guide pulses on time."""
        while True:
            self.tick()
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), self._seconds_to_next_event())
            except TimeoutError:
                pass
