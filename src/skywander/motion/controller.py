"""Pure motion planner in steps: velocity ramps and trapezoidal moves.

Software drivers (simulated, GPIO) advance it in time and turn its position into steps.
"""

import math
from enum import Enum, auto


class _Mode(Enum):
    IDLE = auto()
    VELOCITY = auto()
    POSITION = auto()
    STOPPING = auto()


def _approach(value: float, goal: float, max_change: float) -> float:
    if value < goal:
        return min(goal, value + max_change)
    return max(goal, value - max_change)


class MotionController:
    def __init__(self, acceleration: float, abort_deceleration: float) -> None:
        if acceleration <= 0 or abort_deceleration <= 0:
            raise ValueError("acceleration and abort deceleration must be positive")
        self.acceleration = acceleration
        self.abort_deceleration = abort_deceleration
        self.position = 0.0
        self.velocity = 0.0
        self._mode = _Mode.IDLE
        self._target_velocity = 0.0
        self._target_position = 0.0
        self._max_speed = 0.0
        self._stop_deceleration = acceleration

    @property
    def is_moving(self) -> bool:
        return self._mode is not _Mode.IDLE

    def set_velocity(self, velocity: float) -> None:
        self._target_velocity = velocity
        if velocity == 0.0 and self.velocity == 0.0:
            self._mode = _Mode.IDLE
        else:
            self._mode = _Mode.VELOCITY

    def move_to(self, target: float, max_speed: float) -> None:
        if max_speed <= 0:
            raise ValueError("max_speed must be positive")
        self._target_position = target
        self._max_speed = max_speed
        self._mode = _Mode.POSITION

    def stop(self) -> None:
        self._begin_stop(self.acceleration)

    def emergency_stop(self) -> None:
        self._begin_stop(self.abort_deceleration)

    def _begin_stop(self, deceleration: float) -> None:
        if self._mode is _Mode.IDLE:
            return
        self._stop_deceleration = deceleration
        self._mode = _Mode.STOPPING

    def set_position(self, position: float) -> None:
        self.position = position
        self.velocity = 0.0
        self._mode = _Mode.IDLE

    def advance(self, dt: float) -> None:
        if self._mode is _Mode.IDLE or dt <= 0:
            return
        if self._mode is _Mode.VELOCITY:
            self.velocity = _approach(self.velocity, self._target_velocity, self.acceleration * dt)
        elif self._mode is _Mode.STOPPING:
            self.velocity = _approach(self.velocity, 0.0, self._stop_deceleration * dt)
        else:
            self._advance_position_mode(dt)
            return
        self.position += self.velocity * dt
        if self.velocity == 0.0 and (
            self._mode is _Mode.STOPPING or self._target_velocity == 0.0
        ):
            self._mode = _Mode.IDLE

    def _advance_position_mode(self, dt: float) -> None:
        distance = self._target_position - self.position
        landing_speed = math.sqrt(2.0 * self.acceleration) + self.acceleration * dt
        if abs(distance) < 1.0 and abs(self.velocity) <= landing_speed:
            self.position = self._target_position
            self.velocity = 0.0
            self._mode = _Mode.IDLE
            return
        braking_speed = math.sqrt(2.0 * self.acceleration * abs(distance))
        desired = math.copysign(min(self._max_speed, braking_speed), distance)
        self.velocity = _approach(self.velocity, desired, self.acceleration * dt)
        self.position += self.velocity * dt
