"""Goto as a state machine (OnStepX `Goto::poll`): legs, settle, watchdog, abort."""

from collections.abc import Callable, Sequence

from skywander.application.operation import OperationState
from skywander.application.status import MountState
from skywander.domain.coordinates import AxisAngles
from skywander.domain.pier import axes_distance
from skywander.motion.axis import Axis

Destination = Callable[[], AxisAngles]
ARRIVAL_TOLERANCE_DEG = 0.01
WATCHDOG_SECONDS = 15.0
PROGRESS_EPSILON_DEG = 0.001


def fixed(axes: AxisAngles) -> Destination:
    return lambda: axes


class GotoOperation:
    """Visits each leg in order; a leg's destination is re-evaluated every tick, so a
    sidereal target keeps moving while the mount slews to it."""

    def __init__(
        self,
        axes: tuple[Axis, Axis],
        legs: Sequence[Destination],
        speed_deg_s: float,
        settle_seconds: float,
        kind: MountState = MountState.SLEWING,
    ) -> None:
        if not legs:
            raise ValueError("a goto needs at least one leg")
        self._axes = axes
        self._legs = list(legs)
        self._speed = speed_deg_s
        self._settle_seconds = settle_seconds
        self._kind = kind
        self._leg = 0
        self._settle_until: float | None = None
        self._aborting = False
        self._error: str | None = None
        self._best_distance = float("inf")
        self._last_progress: float | None = None
        step = max(1.0 / axis.steps_per_degree for axis in axes)
        self._tolerance = max(ARRIVAL_TOLERANCE_DEG, step)

    @property
    def kind(self) -> MountState:
        return self._kind

    @property
    def error(self) -> str | None:
        return self._error

    def abort(self) -> None:
        if not self._aborting:
            self._aborting = True
            for axis in self._axes:
                axis.emergency_stop()

    def _position(self) -> AxisAngles:
        return AxisAngles(self._axes[0].angle, self._axes[1].angle)

    def _stopped(self) -> bool:
        return not any(axis.is_moving for axis in self._axes)

    def tick(self, now: float) -> OperationState:
        if self._aborting:
            return self._abort_state()
        destination = self._legs[self._leg]()
        for axis, angle in zip(self._axes, (destination.axis1, destination.axis2), strict=True):
            axis.move_to(angle, self._speed)
        distance = axes_distance(self._position(), destination)
        if self._watchdog_expired(distance, now):
            self._error = "goto timed out without progress"
            self.abort()
            return OperationState.RUNNING
        if distance > self._tolerance or not self._stopped():
            return OperationState.RUNNING
        if self._leg < len(self._legs) - 1:
            self._leg += 1
            self._best_distance = float("inf")
            return OperationState.RUNNING
        if self._settle_until is None:
            self._settle_until = now + self._settle_seconds
        return OperationState.DONE if now >= self._settle_until else OperationState.RUNNING

    def _abort_state(self) -> OperationState:
        if not self._stopped():
            return OperationState.RUNNING
        return OperationState.FAILED if self._error else OperationState.ABORTED

    def _watchdog_expired(self, distance: float, now: float) -> bool:
        if self._last_progress is None or distance < self._best_distance - PROGRESS_EPSILON_DEG:
            self._best_distance = min(distance, self._best_distance)
            self._last_progress = now
            return False
        return distance > self._tolerance and now - self._last_progress > WATCHDOG_SECONDS
