from datetime import UTC, datetime

import pytest

from skywander.astro.clock import FakeClock
from skywander.motion.axis import Axis, AxisConfig
from skywander.motion.simulated import SimulatedDriver


def make_axis(**overrides: object) -> tuple[Axis, SimulatedDriver, FakeClock]:
    clock = FakeClock(datetime(2026, 12, 2, tzinfo=UTC))
    config = AxisConfig(**overrides)  # type: ignore[arg-type]
    driver = SimulatedDriver(
        clock,
        acceleration=config.acceleration_deg_s2 * config.steps_per_degree,
        abort_deceleration=config.abort_deceleration_deg_s2 * config.steps_per_degree,
    )
    return Axis(driver, config), driver, clock


def test_steps_per_degree_from_mechanics() -> None:
    assert AxisConfig().steps_per_degree == pytest.approx(200 * 1 * 99.5 / 360)
    assert AxisConfig(microsteps=16).steps_per_degree == pytest.approx(200 * 16 * 99.5 / 360)


def test_move_to_reaches_angle() -> None:
    axis, _, clock = make_axis()
    axis.move_to(10.0)
    clock.advance(10)
    assert not axis.is_moving
    assert axis.angle == pytest.approx(10.0, abs=1 / axis.steps_per_degree)


def test_reversed_axis_flips_driver_direction_only() -> None:
    axis, driver, clock = make_axis(reversed=True)
    axis.move_to(5.0)
    clock.advance(10)
    assert driver.position < 0
    assert axis.angle == pytest.approx(5.0, abs=1 / axis.steps_per_degree)


def test_set_rate_moves_at_degrees_per_second() -> None:
    axis, _, clock = make_axis()
    axis.set_rate(0.5)
    clock.advance(11)
    assert axis.rate == pytest.approx(0.5)
    assert axis.angle == pytest.approx(0.5 * 11 - 0.5**2 / (2 * 2.0), abs=0.01)


def test_set_angle_redefines_position_without_motion() -> None:
    axis, _, clock = make_axis()
    axis.set_angle(90.0)
    clock.advance(1)
    assert axis.angle == pytest.approx(90.0)
    assert not axis.is_moving


def test_backlash_is_taken_up_on_reversal() -> None:
    axis, driver, clock = make_axis(backlash_steps=10)
    axis.move_to(1.0)
    clock.advance(10)
    assert axis.angle == pytest.approx(1.0, abs=1 / axis.steps_per_degree)
    axis.move_to(0.0)
    clock.advance(10)
    assert axis.angle == pytest.approx(0.0, abs=1 / axis.steps_per_degree)
    assert driver.position == pytest.approx(-5)
