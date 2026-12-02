"""Turns the motion planner into individual step pulses with precise timing."""

import logging
import os
import threading
import time
from collections.abc import Callable

from skywander.motion.controller import MotionController

log = logging.getLogger(__name__)

IDLE_POLL_SECONDS = 0.002
MAX_WAIT_SECONDS = 0.005  # re-plan at least this often so accelerations stay smooth
SPIN_SECONDS = 0.001  # final stretch busy-waited for sub-millisecond accuracy
REALTIME_PRIORITY = 50


class StepGenerator:
    """Pure: integrates the planner up to a time and reports the whole steps crossed."""

    def __init__(self, acceleration: float, abort_deceleration: float, start_time: float) -> None:
        self.controller = MotionController(acceleration, abort_deceleration)
        self.emitted = 0
        self._last = start_time

    def set_position(self, steps: float) -> None:
        self.controller.set_position(steps)
        self.emitted = round(steps)

    def advance_to(self, now: float) -> list[int]:
        elapsed, self._last = now - self._last, now
        if elapsed > 0:
            self.controller.advance(elapsed)
        target = round(self.controller.position)
        direction = 1 if target > self.emitted else -1
        steps = [direction] * abs(target - self.emitted)
        self.emitted = target
        return steps

    def seconds_to_next_step(self) -> float | None:
        """Time until the planner crosses the next half-step boundary; None when idle."""
        if not self.controller.is_moving:
            return None
        velocity = self.controller.velocity
        if abs(velocity) < 1e-9:
            return SPIN_SECONDS  # starting from rest: check again shortly
        direction = 1.0 if velocity > 0 else -1.0
        boundary = self.emitted + 0.5 * direction
        distance = (boundary - self.controller.position) * direction
        return max(0.0, distance) / abs(velocity)


def _raise_priority() -> None:
    sched_setscheduler: Callable[..., None] | None = getattr(os, "sched_setscheduler", None)
    sched_param: Callable[[int], object] | None = getattr(os, "sched_param", None)
    sched_fifo: int | None = getattr(os, "SCHED_FIFO", None)
    if sched_setscheduler is None or sched_param is None or sched_fifo is None:
        return
    try:
        sched_setscheduler(0, sched_fifo, sched_param(REALTIME_PRIORITY))
    except PermissionError:
        log.warning("stepper thread runs without real-time priority (grant CAP_SYS_NICE)")


class StepperThread:
    """Background thread that services a step source until stopped."""

    def __init__(self, name: str, service: Callable[[float], float | None]) -> None:
        self._service = service
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=1.0)

    def _run(self) -> None:
        _raise_priority()
        clock = time.perf_counter
        while not self._stop.is_set():
            wait = self._service(clock())
            if wait is None:
                time.sleep(IDLE_POLL_SECONDS)
                continue
            deadline = clock() + min(wait, MAX_WAIT_SECONDS)
            if deadline - clock() > SPIN_SECONDS:
                time.sleep(deadline - clock() - SPIN_SECONDS)
            while clock() < deadline:
                pass
