from skywander.motion.gpio import GpioStepDirDriver
from skywander.motion.stepper_loop import StepGenerator


class FakePins:
    def __init__(self) -> None:
        self.events: list[str] = []

    def set_direction(self, forward: bool) -> None:
        self.events.append("dir+" if forward else "dir-")

    def pulse(self) -> None:
        self.events.append("step")

    def set_enabled(self, enabled: bool) -> None:
        self.events.append("on" if enabled else "off")

    def close(self) -> None:
        self.events.append("closed")


def drive(driver: GpioStepDirDriver, seconds: float, start: float = 0.0,
          dt: float = 0.0002) -> float:
    now = start
    for _ in range(round(seconds / dt)):
        now += dt
        driver.service(now)
    return now


def test_generator_emits_one_step_per_whole_step_of_travel() -> None:
    generator = StepGenerator(acceleration=1000, abort_deceleration=8000, start_time=0.0)
    generator.controller.move_to(200, max_speed=400)
    steps: list[int] = []
    now = 0.0
    while now < 2.0:
        now += 0.0003
        steps += generator.advance_to(now)
    assert steps == [1] * 200


def test_generator_time_to_next_step_follows_velocity() -> None:
    generator = StepGenerator(acceleration=1e9, abort_deceleration=1e9, start_time=0.0)
    generator.controller.set_velocity(100)
    generator.advance_to(0.0001)
    assert 0.0 < generator.seconds_to_next_step() <= 0.0101


def test_idle_generator_has_no_next_step() -> None:
    generator = StepGenerator(acceleration=1000, abort_deceleration=8000, start_time=0.0)
    assert generator.seconds_to_next_step() is None


def test_driver_counts_pulses_and_sets_direction_before_stepping() -> None:
    pins = FakePins()
    driver = GpioStepDirDriver(pins, acceleration=1000, abort_deceleration=8000, start_thread=False)
    driver.move_to(50, max_speed=400)
    now = drive(driver, 1.0)
    assert driver.position == 50
    driver.move_to(40, max_speed=400)
    drive(driver, 1.0, start=now)
    assert driver.position == 40
    assert pins.events[:2] == ["on", "dir+"]
    first_reverse = pins.events.index("dir-")
    assert pins.events[first_reverse + 1] == "step"
    assert pins.events.count("step") == 60


def test_close_disables_motor() -> None:
    pins = FakePins()
    driver = GpioStepDirDriver(pins, acceleration=1000, abort_deceleration=8000, start_thread=False)
    driver.close()
    assert pins.events[-2:] == ["off", "closed"]


def test_real_thread_reaches_target() -> None:
    import time

    pins = FakePins()
    driver = GpioStepDirDriver(pins, acceleration=100_000, abort_deceleration=200_000)
    try:
        driver.move_to(300, max_speed=2000)
        deadline = time.monotonic() + 2.0
        while driver.is_moving and time.monotonic() < deadline:
            time.sleep(0.01)
        assert driver.position == 300
        assert pins.events.count("step") == 300
    finally:
        driver.close()
