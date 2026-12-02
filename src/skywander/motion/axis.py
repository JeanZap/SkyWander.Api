"""One mount axis in instrument degrees, on top of a step-based driver."""

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from skywander.motion.driver import AxisDriver


@dataclass(frozen=True)
class AxisConfig:
    motor_steps_per_rev: int = 200
    microsteps: int = 1
    gear_ratio: float = 99.5
    reversed: bool = False
    backlash_steps: int = 0
    max_rate_deg_s: float = 3.0
    acceleration_deg_s2: float = 2.0
    abort_deceleration_deg_s2: float = 8.0

    @property
    def steps_per_degree(self) -> float:
        return self.motor_steps_per_rev * self.microsteps * self.gear_ratio / 360.0


class Axis:
    """Converts instrument angles to motor steps (direction, gearing, backlash dead band)."""

    def __init__(self, driver: "AxisDriver", config: AxisConfig) -> None:
        self._driver = driver
        self._config = config
        self._direction = -1.0 if config.reversed else 1.0
        self._half_backlash = config.backlash_steps / 2.0
        self._instrument_steps = self._motor_steps()

    @property
    def config(self) -> AxisConfig:
        return self._config

    @property
    def steps_per_degree(self) -> float:
        return self._config.steps_per_degree

    @property
    def max_rate(self) -> float:
        return self._config.max_rate_deg_s

    def _motor_steps(self) -> float:
        return self._driver.position * self._direction

    def _update_backlash(self) -> float:
        motor = self._motor_steps()
        slack = motor - self._instrument_steps
        if slack > self._half_backlash:
            self._instrument_steps = motor - self._half_backlash
        elif slack < -self._half_backlash:
            self._instrument_steps = motor + self._half_backlash
        return self._instrument_steps

    @property
    def angle(self) -> float:
        return self._update_backlash() / self.steps_per_degree

    @property
    def rate(self) -> float:
        return self._driver.velocity * self._direction / self.steps_per_degree

    @property
    def is_moving(self) -> bool:
        return self._driver.is_moving

    def set_angle(self, degrees: float) -> None:
        steps = degrees * self.steps_per_degree
        self._driver.set_position(steps * self._direction)
        self._instrument_steps = steps

    def set_rate(self, degrees_per_second: float) -> None:
        self._update_backlash()
        self._driver.set_velocity(degrees_per_second * self.steps_per_degree * self._direction)

    def move_to(self, degrees: float, speed: float | None = None) -> None:
        target = degrees * self.steps_per_degree
        travel = math.copysign(1.0, target - self._update_backlash())
        motor_target = (target + travel * self._half_backlash) * self._direction
        if not self._driver.is_moving and abs(motor_target - self._driver.position) < 0.5:
            return  # already there: do not wake the driver for a sub-step move
        max_speed = min(speed or self.max_rate, self.max_rate) * self.steps_per_degree
        self._driver.move_to(motor_target, max_speed)

    def stop(self) -> None:
        self._driver.stop()

    def emergency_stop(self) -> None:
        self._driver.emergency_stop()
