import pytest

from skywander.motion.controller import MotionController
from skywander.motion.sense import Debouncer


def run(controller: MotionController, seconds: float, dt: float = 0.001) -> None:
    for _ in range(round(seconds / dt)):
        controller.advance(dt)


def test_move_to_follows_trapezoid_and_lands_exactly() -> None:
    controller = MotionController(acceleration=1000, abort_deceleration=8000)
    controller.move_to(1000, max_speed=500)
    run(controller, 2.3)
    assert controller.is_moving
    run(controller, 0.3)
    assert not controller.is_moving
    assert controller.position == 1000


def test_move_to_backwards() -> None:
    controller = MotionController(acceleration=1000, abort_deceleration=8000)
    controller.move_to(-50, max_speed=500)
    run(controller, 1.0)
    assert controller.position == -50
    assert controller.velocity == 0


def test_set_velocity_ramps_with_acceleration() -> None:
    controller = MotionController(acceleration=1000, abort_deceleration=8000)
    controller.set_velocity(100)
    run(controller, 1.0)
    assert controller.position == pytest.approx(95, abs=0.5)
    assert controller.velocity == pytest.approx(100)


def test_retargeting_while_moving_keeps_velocity_continuous() -> None:
    controller = MotionController(acceleration=1000, abort_deceleration=8000)
    controller.move_to(10_000, max_speed=500)
    run(controller, 1.0)
    before = controller.velocity
    controller.move_to(20_000, max_speed=500)
    controller.advance(0.001)
    assert controller.velocity == pytest.approx(before, abs=1.0)


def test_emergency_stop_is_shorter_than_stop() -> None:
    def stopping_distance(emergency: bool) -> float:
        controller = MotionController(acceleration=1000, abort_deceleration=8000)
        controller.set_velocity(500)
        run(controller, 1.0)
        start = controller.position
        controller.emergency_stop() if emergency else controller.stop()
        run(controller, 1.0)
        assert not controller.is_moving
        return controller.position - start

    assert stopping_distance(emergency=True) < stopping_distance(emergency=False) / 4


def test_set_position_does_not_move() -> None:
    controller = MotionController(acceleration=1000, abort_deceleration=8000)
    controller.set_position(1234)
    run(controller, 0.1)
    assert controller.position == 1234
    assert not controller.is_moving


def test_debouncer_ignores_short_glitch() -> None:
    debouncer = Debouncer(stable_seconds=0.020)
    assert debouncer.update(False, 0.000) is False
    assert debouncer.update(True, 0.010) is False
    assert debouncer.update(False, 0.015) is False
    assert debouncer.update(False, 0.040) is False
    assert debouncer.update(True, 0.050) is False
    assert debouncer.update(True, 0.071) is True


def test_zero_velocity_settles_to_idle() -> None:
    controller = MotionController(acceleration=1000, abort_deceleration=8000)
    controller.set_velocity(100)
    run(controller, 0.5)
    controller.set_velocity(0)
    run(controller, 0.5)
    assert not controller.is_moving


def test_zero_velocity_request_while_idle_stays_idle() -> None:
    controller = MotionController(acceleration=1000, abort_deceleration=8000)
    controller.set_velocity(0)
    assert not controller.is_moving
