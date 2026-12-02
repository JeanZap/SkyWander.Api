"""MountService: the single owner of the mount. Every adapter goes through it.

Public methods are synchronous and never block: they validate, change intent and return.
Motion happens in `tick()`, which `run()` calls about ten times a second.
"""

import asyncio
import contextlib
import logging
from dataclasses import dataclass, replace

from skywander.application.goto import Destination, GotoOperation, fixed
from skywander.application.limits_monitor import LimitsMonitor, meridian_flip_preference
from skywander.application.motion_rates import direction_to_axis_rates
from skywander.application.operation import Operation, OperationState
from skywander.application.status import (
    SIDEREAL_ARCSEC_PER_SECOND,
    AlignmentStatus,
    AxisId,
    GuideDirection,
    MountState,
    MountStatus,
    PositionTrust,
    TrackingRate,
)
from skywander.application.tracker import Tracker, axes_for_target
from skywander.application.waypoints import avoidance_waypoint
from skywander.astro.astrometry import Astrometry, ObservedPosition
from skywander.astro.clock import Clock
from skywander.astro.site import Site
from skywander.config import MountConfig, StartupMode
from skywander.domain.angles import normalize_360
from skywander.domain.coordinates import AxisAngles, EquatorialCoordinate, HourAngleCoordinate
from skywander.domain.errors import Busy, InvalidRequest, NotTrusted, OutsideLimits, Parked
from skywander.domain.geometry import GemGeometry
from skywander.domain.limits import LimitPolicy
from skywander.domain.pier import PierSide, PierSidePreference, PierSideSelector
from skywander.domain.pointing_model import (
    AlignmentStar,
    ModelTerms,
    PointingModel,
    fit_model,
)
from skywander.motion.axis import Axis
from skywander.persistence.store import MemoryModelStore, ModelStore, MountSnapshot, StateStore

log = logging.getLogger(__name__)

TICK_SECONDS = 0.1
POSITION_TOLERANCE_DEG = 0.01
SETTLED_RATE_DEG_S = 0.001
MIN_ALIGNMENT_STARS = 2
MAX_ALIGNMENT_STARS = 9  # OnStepX ALIGN_MAX_STARS for a GEM


@dataclass(frozen=True)
class _Pointing:
    axes: AxisAngles
    position: HourAngleCoordinate
    side: PierSide


@dataclass
class _GuidePulse:
    direction: GuideDirection
    until: float


@dataclass
class _AlignmentSession:
    expected: int
    stars: list[AlignmentStar]


@dataclass(frozen=True)
class _GotoPlan:
    side: PierSide
    legs: list[Destination]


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
        model_store: ModelStore | None = None,
    ) -> None:
        self._axes = (axis1, axis2)
        self._astrometry = astrometry
        self._clock = clock
        self._limits = limits
        self._store = store
        self._config = config
        self._model_store = model_store or MemoryModelStore()
        self._selector = PierSideSelector()
        self._tracker = Tracker(astrometry, limits.geometry)
        self._limits_monitor = LimitsMonitor()
        self._position_tolerance = max(
            POSITION_TOLERANCE_DEG, *(1.0 / axis.steps_per_degree for axis in self._axes)
        )

        self._trust = PositionTrust.UNKNOWN
        self._pier_side = PierSide.EAST
        self._parked = False
        self._tracking = False
        self._first_goto = True
        self._tracking_rate = TrackingRate.SIDEREAL
        self._target: EquatorialCoordinate | None = None
        self._settling = False  # re-anchor the target until manual motion has decelerated
        self._manual_rates = [0.0, 0.0]
        self._guides: dict[bool, _GuidePulse] = {}  # keyed by "is declination"
        self._operation: Operation | None = None
        self._on_operation_done: list[tuple[OperationState, str | None]] = []
        self._last_error: str | None = None
        self._park_axes: AxisAngles | None = None
        self._last_goto_target: EquatorialCoordinate | None = None
        self._alignment: _AlignmentSession | None = None
        self._rms_arcsec: float | None = None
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
        """OnStepX default home: pointing at the visible pole, counterweight down."""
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
            abs(axes.axis1 - reference.axis1) <= self._position_tolerance
            and abs(axes.axis2 - reference.axis2) <= self._position_tolerance
        )

    def _state(self) -> MountState:
        if self._parked:
            return MountState.PARKED
        if self._operation is not None:
            return self._operation.kind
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
            slewing=state in (MountState.SLEWING, MountState.PARKING)
            or (any(self._manual_rates) and moving),
            pulse_guiding=bool(self._guides),
            last_error=self._last_error,
            alignment=self._alignment_status(),
        )

    def _alignment_status(self) -> AlignmentStatus:
        session = self._alignment
        model = self.geometry.model
        return AlignmentStatus(
            active=session is not None,
            stars_recorded=0 if session is None else len(session.stars),
            stars_expected=0 if session is None else session.expected,
            model_active=model is not None,
            rms_arcsec=self._rms_arcsec if model is not None else None,
            terms=ModelTerms.NONE if model is None else model.terms,
        )

    def destination_side(self, target: EquatorialCoordinate) -> PierSide:
        """Pier side a goto to `target` would end on (ASCOM DestinationSideOfPier)."""
        return self._plan_goto(target, self._config.pier_side_preference).side

    # ------------------------------------------------------------------ guards

    def _require_unparked(self) -> None:
        if self._parked:
            raise Parked()

    def _require_trusted(self) -> None:
        if self._trust is not PositionTrust.TRUSTED:
            raise NotTrusted()

    def _require_no_operation(self, activity: str) -> None:
        if self._operation is not None:
            raise Busy(f"cannot {activity} during {self._operation.kind.value}")

    # ------------------------------------------------------------------ position

    def reset_at_home(self) -> None:
        """Declare that the mount sits at the home position now (OnStepX "reset at home")."""
        self._require_unparked()
        self._require_no_operation("reset at home")
        if self._alignment is not None:
            # the axis counters restart from home: earlier stars no longer share their frame
            log.warning("reset at home ends the alignment session; its stars are discarded")
            self._alignment = None
        self._stop_all_motion()
        self._tracking = False
        self._target = None
        self._set_axes(self.home_axes)
        self._trust = PositionTrust.TRUSTED
        self._first_goto = True
        self._last_error = None
        log.info("reset at home %s", self.home_axes)

    def _set_axes(self, axes: AxisAngles) -> None:
        self._axes[0].set_angle(axes.axis1)
        self._axes[1].set_angle(axes.axis2)
        self._pier_side = self.geometry.from_axes(axes, last_side=self._pier_side)[1]
        self._limits_monitor.reset()

    def sync(self, target: EquatorialCoordinate) -> None:
        """Declare that the mount points at `target` (ICRS). Establishes position trust.

        During an alignment session the sync records an alignment star instead."""
        if self._alignment is not None:
            self.align_add_star(target)
            return
        self._sync(target)

    def _sync(self, target: EquatorialCoordinate) -> None:
        self._require_unparked()
        self._require_no_operation("sync")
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
        self._set_axes(reachable[side])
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

    # ------------------------------------------------------------------ goto

    def _plan_goto(
        self, target: EquatorialCoordinate, preference: PierSidePreference
    ) -> _GotoPlan:
        pointing = self._pointing()
        now = self._clock.utc()
        observed = self._astrometry.icrs_to_observed(target, now)
        position = HourAngleCoordinate(observed.ha, observed.dec)
        reachable = self._limits.reachable_axes(position, pointing.axes.axis1)
        side = self._selector.select(
            reachable,
            pointing.axes,
            pointing.side,
            preference,
            at_home=self._is_at(pointing.axes, self.home_axes),
            target_ha=position.ha,
        )
        reference = [reachable[side].axis1]

        def moving_target() -> AxisAngles:
            axes = axes_for_target(
                self._astrometry, self.geometry, target, side, self._clock.utc(), reference[0]
            )
            reference[0] = axes.axis1
            return axes

        legs: list[Destination] = [moving_target]
        if side is not pointing.side and self._config.meridian_flip_waypoint:
            legs[0:0] = self._flip_legs(pointing)
        return _GotoPlan(side, legs)

    def _flip_legs(self, pointing: _Pointing) -> list[Destination]:
        """Legs before the destination on a pier flip: optional horizon avoidance, then home.

        Like OnStepX, home and the waypoint are raw mount coordinates: the model is skipped."""
        raw = replace(self.geometry, model=None)
        home = raw.from_axes(self.home_axes, last_side=None)[0]
        waypoint = avoidance_waypoint(
            pointing.position,
            self.geometry.altitude(pointing.position),
            pointing.side,
            pointing.position.ha,
            self.geometry.latitude,
            home,
        )
        legs: list[Destination] = []
        if waypoint is not None:
            legs.append(fixed(raw.to_axes(waypoint, PierSide.EAST)))
        legs.append(fixed(self.home_axes))
        return legs

    def goto(
        self, target: EquatorialCoordinate, preference: PierSidePreference | None = None
    ) -> None:
        """Slew to `target` (ICRS) and track it."""
        self._goto(target, preference)
        self._last_goto_target = target

    def _goto(
        self, target: EquatorialCoordinate, preference: PierSidePreference | None = None
    ) -> None:
        self._require_unparked()
        self._require_trusted()
        if self._operation is not None:
            self._operation.abort()  # OnStepX: a goto request during a goto aborts it
            raise Busy("goto requested while slewing; current slew aborted")
        plan = self._plan_goto(target, preference or self._config.pier_side_preference)
        self._manual_rates = [0.0, 0.0]
        self._guides.clear()
        if self._first_goto:
            self._tracking = True
            self._first_goto = False
        self._target = target if self._tracking else None
        self._last_error = None
        self._start(
            GotoOperation(
                self._axes, plan.legs, self._config.goto_rate_deg_s,
                self._config.goto_settle_seconds,
            )
        )
        log.info("goto RA %.4f Dec %.4f, %s side", target.ra, target.dec, plan.side.value)

    def goto_jnow(self, target: EquatorialCoordinate) -> None:
        self.goto(self._astrometry.jnow_to_icrs(target, self._clock.utc()))

    # ------------------------------------------------------------------ startup and park

    @property
    def park_axes(self) -> AxisAngles:
        return self._park_axes or self.home_axes

    def startup(self, mode: StartupMode) -> None:
        """Establish the position at boot: restored park, else assumed home (OnStepX)."""
        terms = self._model_store.load()
        if terms is not None:
            self._install_model(PointingModel(terms, self.geometry.latitude))
            log.info("restored pointing model %s", terms)
        snapshot = self._store.load()
        if snapshot is not None:
            self._park_axes = snapshot.park_axes
        if snapshot is not None and snapshot.parked:
            self._set_axes(snapshot.axes)
            self._pier_side = snapshot.pier_side
            self._trust = PositionTrust.TRUSTED
            self._parked = True
            log.info("restored parked position %s", snapshot.axes)
        elif snapshot is not None:
            # the last session ended without parking: the mount may be anywhere
            log.warning("last session was not parked: reset at home or sync before goto")
        elif mode is StartupMode.ASSUME_HOME:
            self.reset_at_home()
        else:
            log.info("position unknown: sync or reset at home before goto")

    def _save(self, parked: bool) -> None:
        pointing = self._pointing()
        self._store.save(
            MountSnapshot(
                axes=pointing.axes,
                pier_side=pointing.side,
                parked=parked,
                park_axes=self._park_axes,
                park_side=None
                if self._park_axes is None
                else self.geometry.from_axes(self._park_axes, last_side=None)[1],
            )
        )

    def set_park(self) -> None:
        """Use the current axis position as the park position."""
        self._require_unparked()
        self._require_trusted()
        self._require_no_operation("set park")
        self._park_axes = self._pointing().axes
        self._save(parked=False)

    def park(self) -> None:
        self._require_trusted()
        if self._parked:
            return
        self._require_no_operation("park")
        self._stop_all_motion()
        self._tracking = False
        self._target = None
        self._start(self._axes_goto(self.park_axes, kind=MountState.PARKING))

    def unpark(self) -> None:
        if not self._parked:
            return
        self._parked = False
        self._last_error = None
        self._save(parked=False)

    def goto_home(self) -> None:
        self._require_unparked()
        self._require_trusted()
        self._require_no_operation("go home")
        self._stop_all_motion()
        self._tracking = False
        self._target = None
        self._start(self._axes_goto(self.home_axes))

    def _axes_goto(self, axes: AxisAngles, kind: MountState = MountState.SLEWING) -> GotoOperation:
        legs: list[Destination] = [fixed(axes)]
        side = self.geometry.from_axes(axes, last_side=self._pier_side)[1]
        pointing = self._pointing()
        if side is not pointing.side and self._config.meridian_flip_waypoint:
            legs[0:0] = self._flip_legs(pointing)
        return GotoOperation(
            self._axes, legs, self._config.goto_rate_deg_s, settle_seconds=0.0, kind=kind
        )

    def _start(self, operation: Operation) -> None:
        self._operation = operation
        self._wake.set()

    # ------------------------------------------------------------------ tracking and motion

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
        if rate_deg_s:
            self._require_no_operation("move")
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
        self._require_no_operation("pulse guide")
        if duration_ms <= 0:
            return
        until = self._clock.monotonic() + duration_ms / 1000.0
        self._guides[direction.is_declination] = _GuidePulse(direction, until)
        self._apply_rates()
        self._wake.set()

    def abort(self) -> None:
        """Stop every commanded motion. Tracking keeps its state (ASCOM AbortSlew)."""
        if self._operation is not None:
            self._operation.abort()
        self._manual_rates = [0.0, 0.0]
        self._guides.clear()
        self._settling = True
        self._apply_rates()

    def _stop_all_motion(self) -> None:
        self._manual_rates = [0.0, 0.0]
        self._guides.clear()
        for axis in self._axes:
            axis.stop()

    def set_site(self, site: Site) -> None:
        """Update the site (clients such as Ekos send theirs). Switching hemisphere would
        reinterpret the declination axis mid-session, so it needs a config change instead."""
        if (site.latitude < 0) != (self.site.latitude < 0):
            raise InvalidRequest("changing hemisphere requires editing the configuration")
        self._astrometry.set_site(site)
        model = self.geometry.model
        self._set_geometry(
            replace(
                self.geometry,
                latitude=site.latitude,
                model=None if model is None else PointingModel(model.terms, site.latitude),
            )
        )

    def _set_geometry(self, geometry: GemGeometry) -> None:
        self._limits = LimitPolicy(self._limits.limits, geometry)
        self._tracker = Tracker(self._astrometry, geometry)
        if self._tracking and self._operation is None and self._target is not None:
            # the target was anchored through the old geometry: re-anchor it where the
            # axes point now, or tracking would drive them by the geometry difference
            self._target = self._current_icrs(self._pointing())

    def _install_model(self, model: PointingModel | None) -> None:
        self._set_geometry(replace(self.geometry, model=model))

    # ------------------------------------------------------------------ alignment

    def align_start(self, stars: int) -> None:
        """Open an alignment session of `stars` stars (OnStepX `:An#`); clears the model.

        The saved model is kept until a new fit succeeds or the model is cleared, so a
        session interrupted by a power cut leaves the previous model for the next boot."""
        self._require_unparked()
        self._require_no_operation("start alignment")
        if not MIN_ALIGNMENT_STARS <= stars <= MAX_ALIGNMENT_STARS:
            raise InvalidRequest(
                f"alignment needs {MIN_ALIGNMENT_STARS} to {MAX_ALIGNMENT_STARS} stars"
            )
        self._install_model(None)
        self._rms_arcsec = None
        self._alignment = _AlignmentSession(stars, [])
        log.info("alignment started: %d stars", stars)

    def align_add_star(self, target: EquatorialCoordinate | None = None) -> None:
        """Record that the centred star is `target` (ICRS), by default the last goto target
        (OnStepX `:A+#`). The first star also syncs; the last one fits the model."""
        self._require_unparked()
        self._require_no_operation("add an alignment star")
        session = self._alignment
        if session is None:
            raise InvalidRequest("no alignment in progress")
        if target is None:
            self._require_trusted()
            target = self._last_goto_target
            if target is None:
                raise InvalidRequest("no goto target to use as alignment star")
        if not session.stars:
            self._sync(target)
        pointing = self._pointing()
        observed = self._astrometry.icrs_to_observed(target, self._clock.utc())
        raw = replace(self.geometry, model=None)
        mount, side = raw.from_axes(pointing.axes, last_side=pointing.side)
        session.stars.append(
            AlignmentStar(HourAngleCoordinate(observed.ha, observed.dec), mount, side)
        )
        log.info("alignment star %d of %d recorded", len(session.stars), session.expected)
        if len(session.stars) == session.expected:
            self._finish_alignment(session)

    def _finish_alignment(self, session: _AlignmentSession) -> None:
        try:
            result = fit_model(session.stars, self.geometry.latitude)
        except InvalidRequest:
            session.stars.pop()  # let the user re-centre and add the last star again
            raise
        self._install_model(result.model)
        self._rms_arcsec = result.rms_arcsec
        self._alignment = None
        self._model_store.save(result.model.terms)
        log.info(
            "pointing model fitted (%s), rms %.1f arcsec: %s",
            ", ".join(result.fitted), result.rms_arcsec, result.model.terms,
        )

    def align_clear(self) -> None:
        """End any alignment session and remove the pointing model (OnStepX `:AC#`)."""
        self._require_unparked()
        self._require_no_operation("clear alignment")
        self._alignment = None
        self._rms_arcsec = None
        self._install_model(None)
        self._model_store.save(None)
        log.info("pointing model cleared")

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
        if self._parked or self._operation is not None:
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

    def _advance_operation(self, now: float) -> None:
        assert self._operation is not None
        result = self._operation.tick(now)
        if not result.finished:
            return
        operation, self._operation = self._operation, None
        if result is OperationState.FAILED:
            self._last_error = operation.error
            log.warning("%s failed: %s", operation.kind.value, operation.error)
        if result is not OperationState.DONE:
            self._settling = True  # resume tracking wherever the mount stopped
        self._finish_operation(operation, result)

    def _finish_operation(self, operation: Operation, result: OperationState) -> None:
        if operation.kind is MountState.PARKING and result is OperationState.DONE:
            for axis in self._axes:
                axis.set_rate(0.0)
            self._parked = True
            self._save(parked=True)
            log.info("parked")

    def _watch_limits(self) -> None:
        pointing = self._pointing()
        violations = self._limits.violations(pointing.position, pointing.side, pointing.axes)
        fresh = self._limits_monitor.newly_violated(violations)
        if not fresh:
            return
        flip = meridian_flip_preference(fresh, pointing.side)
        if flip is not None and self._config.auto_meridian_flip and self._tracking:
            log.info("automatic meridian flip")
            try:
                self._goto(self._current_icrs(pointing), flip)
                return
            except Exception as error:
                log.warning("automatic meridian flip refused: %s", error)
        violation = sorted(fresh, key=lambda v: v.name)[0]
        log.warning("limit reached: %s", violation.value)
        self._last_error = violation.value
        self._tracking = False
        self._target = None
        self._stop_all_motion()

    def tick(self) -> None:
        now = self._clock.monotonic()
        elapsed, self._last_tick = now - self._last_tick, now
        self._expire_guides(now)
        self._drift_target(elapsed)
        if self._operation is not None:
            self._advance_operation(now)
        if self._operation is None and not self._parked:
            self._watch_limits()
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
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self._seconds_to_next_event())
