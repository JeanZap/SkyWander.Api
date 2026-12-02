"""Driver without hardware: integrates the motion planner on the injected clock."""

from collections.abc import Mapping
from typing import Any

from skywander.astro.clock import Clock
from skywander.motion.axis import AxisConfig
from skywander.motion.controller import MotionController

_MAX_SUBSTEP = 0.01


class SimulatedDriver:
    def __init__(self, clock: Clock, acceleration: float, abort_deceleration: float) -> None:
        self._clock = clock
        self._controller = MotionController(acceleration, abort_deceleration)
        self._last_update = clock.monotonic()

    def _catch_up(self) -> MotionController:
        now = self._clock.monotonic()
        remaining = now - self._last_update
        while remaining > 0:
            step = min(_MAX_SUBSTEP, remaining)
            self._controller.advance(step)
            remaining -= step
        self._last_update = now
        return self._controller

    @property
    def position(self) -> float:
        return round(self._catch_up().position)

    @property
    def velocity(self) -> float:
        return self._catch_up().velocity

    @property
    def is_moving(self) -> bool:
        return self._catch_up().is_moving

    def set_velocity(self, steps_per_second: float) -> None:
        self._catch_up().set_velocity(steps_per_second)

    def move_to(self, steps: float, max_speed: float) -> None:
        self._catch_up().move_to(steps, max_speed)

    def stop(self) -> None:
        self._catch_up().stop()

    def emergency_stop(self) -> None:
        self._catch_up().emergency_stop()

    def set_position(self, steps: float) -> None:
        self._catch_up().set_position(steps)

    def close(self) -> None:
        self._catch_up().emergency_stop()


def create(options: Mapping[str, Any], config: AxisConfig, clock: Clock) -> SimulatedDriver:
    del options
    return SimulatedDriver(
        clock,
        acceleration=config.acceleration_deg_s2 * config.steps_per_degree,
        abort_deceleration=config.abort_deceleration_deg_s2 * config.steps_per_degree,
    )
