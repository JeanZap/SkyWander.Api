"""STEP/DIR/EN stepper driver on Raspberry Pi GPIO (A4988, TMC2209 standalone...)."""

import threading
import time
from collections.abc import Mapping
from typing import Any, Protocol

from skywander.astro.clock import Clock
from skywander.motion.axis import AxisConfig
from skywander.motion.stepper_loop import StepGenerator, StepperThread


class StepDirPins(Protocol):
    def set_direction(self, forward: bool) -> None: ...

    def pulse(self) -> None: ...

    def set_enabled(self, enabled: bool) -> None: ...

    def close(self) -> None: ...


class LgpioStepDirPins:
    def __init__(self, step_pin: int, dir_pin: int, enable_pin: int | None = None,
                 enable_active_low: bool = True, chip: int = 0) -> None:
        from skywander.gpio_pins import _lgpio, open_chip

        self._lg = _lgpio()
        self._handle = open_chip(chip)
        self._step = step_pin
        self._dir = dir_pin
        self._enable = enable_pin
        self._enable_active_low = enable_active_low
        self._lg.gpio_claim_output(self._handle, step_pin, 0)
        self._lg.gpio_claim_output(self._handle, dir_pin, 0)
        if enable_pin is not None:
            self._lg.gpio_claim_output(self._handle, enable_pin, int(enable_active_low))

    def set_direction(self, forward: bool) -> None:
        self._lg.gpio_write(self._handle, self._dir, int(forward))

    def pulse(self) -> None:
        self._lg.gpio_write(self._handle, self._step, 1)
        self._lg.gpio_write(self._handle, self._step, 0)

    def set_enabled(self, enabled: bool) -> None:
        if self._enable is not None:
            self._lg.gpio_write(self._handle, self._enable,
                                int(enabled != self._enable_active_low))

    def close(self) -> None:
        for pin in (self._step, self._dir, self._enable):
            if pin is not None:
                self._lg.gpio_free(self._handle, pin)


class GpioStepDirDriver:
    """AxisDriver on step/dir pins. The planner runs in a real-time thread; every public
    method only changes the plan under a lock, so callers never block on motion."""

    def __init__(self, pins: StepDirPins, acceleration: float, abort_deceleration: float,
                 start_thread: bool = True) -> None:
        self._pins = pins
        self._lock = threading.Lock()
        self._generator = StepGenerator(acceleration, abort_deceleration, time.perf_counter())
        self._forward: bool | None = None
        self._pins.set_enabled(True)  # holding torque: the mount must not drift
        self._thread: StepperThread | None = None
        if start_thread:
            self._thread = StepperThread("stepper", self.service)
            self._thread.start()

    def service(self, now: float) -> float | None:
        """Emit the steps due by `now`; returns seconds until the next step (None if idle)."""
        with self._lock:
            steps = self._generator.advance_to(now)
            wait = self._generator.seconds_to_next_step()
        for step in steps:
            forward = step > 0
            if forward != self._forward:
                self._pins.set_direction(forward)
                self._forward = forward
            self._pins.pulse()
        return wait

    @property
    def position(self) -> float:
        with self._lock:
            return float(self._generator.emitted)

    @property
    def velocity(self) -> float:
        with self._lock:
            return self._generator.controller.velocity

    @property
    def is_moving(self) -> bool:
        with self._lock:
            return self._generator.controller.is_moving

    def set_velocity(self, steps_per_second: float) -> None:
        with self._lock:
            self._generator.controller.set_velocity(steps_per_second)

    def move_to(self, steps: float, max_speed: float) -> None:
        with self._lock:
            self._generator.controller.move_to(steps, max_speed)

    def stop(self) -> None:
        with self._lock:
            self._generator.controller.stop()

    def emergency_stop(self) -> None:
        with self._lock:
            self._generator.controller.emergency_stop()

    def set_position(self, steps: float) -> None:
        with self._lock:
            self._generator.set_position(steps)

    def close(self) -> None:
        if self._thread is not None:
            self._thread.stop()
        self._pins.set_enabled(False)
        self._pins.close()


def create(options: Mapping[str, Any], config: AxisConfig, clock: Clock) -> GpioStepDirDriver:
    del clock  # step timing uses the high-resolution performance counter
    enable_pin = options.get("enable_pin")
    pins = LgpioStepDirPins(
        step_pin=int(options["step_pin"]),
        dir_pin=int(options["dir_pin"]),
        enable_pin=None if enable_pin is None else int(enable_pin),
        enable_active_low=bool(options.get("enable_active_low", True)),
        chip=int(options.get("chip", 0)),
    )
    return GpioStepDirDriver(
        pins,
        acceleration=config.acceleration_deg_s2 * config.steps_per_degree,
        abort_deceleration=config.abort_deceleration_deg_s2 * config.steps_per_degree,
    )
