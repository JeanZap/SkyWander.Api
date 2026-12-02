from dataclasses import replace

import pytest
from helpers.fake_mount import FakeMount, default_status

from skywander.adapters.button import ButtonWatcher, run_action
from skywander.adapters.gamepad.controller import GamepadController
from skywander.adapters.led import led_is_on
from skywander.application.status import GuideDirection, MountState


def controller(**options: object) -> tuple[GamepadController, FakeMount]:
    mount = FakeMount()
    buttons = {"BTN_SOUTH": "toggle_manual", "BTN_EAST": "abort", "BTN_WEST": "goto_home"}
    return GamepadController(mount.as_service(), buttons=buttons, **options), mount  # type: ignore[arg-type]


def test_stick_is_ignored_outside_manual_mode() -> None:
    pad, mount = controller()
    pad.on_axis("x", 1.0)
    assert mount.calls == []


def test_full_stick_moves_at_max_rate_toward_west() -> None:
    pad, mount = controller()
    pad.on_button("BTN_SOUTH", pressed=True)
    pad.on_axis("x", 1.0)
    assert mount.calls[-1] == ("move_direction", (GuideDirection.WEST, pytest.approx(2.0)))


def test_stick_up_moves_north_with_quadratic_response() -> None:
    pad, mount = controller()
    pad.on_button("BTN_SOUTH", pressed=True)
    pad.on_axis("y", -0.56)
    direction, rate = mount.calls[-1][1]
    assert direction is GuideDirection.NORTH
    assert rate == pytest.approx(2.0 * ((0.56 - 0.12) / 0.88) ** 2)


def test_deadzone_produces_no_motion() -> None:
    pad, mount = controller()
    pad.on_button("BTN_SOUTH", pressed=True)
    pad.on_axis("x", 0.05)
    assert mount.calls == []


def test_small_stick_changes_do_not_flood_the_mount() -> None:
    pad, mount = controller()
    pad.on_button("BTN_SOUTH", pressed=True)
    for value in (0.800, 0.801, 0.802, 0.803):
        pad.on_axis("x", value)
    assert len(mount.calls) == 1


def test_leaving_manual_stops_both_axes() -> None:
    pad, mount = controller()
    pad.on_button("BTN_SOUTH", pressed=True)
    pad.on_axis("x", 1.0)
    pad.on_button("BTN_SOUTH", pressed=True)
    assert mount.calls[-2:] == [
        ("move_direction", (GuideDirection.WEST, 0.0)),
        ("move_direction", (GuideDirection.NORTH, 0.0)),
    ]


def test_leaving_manual_can_return_home() -> None:
    pad, mount = controller(release_manual_to_home=True)
    pad.on_button("BTN_SOUTH", pressed=True)
    pad.on_button("BTN_SOUTH", pressed=True)
    assert mount.names()[-1] == "goto_home"


def test_mapped_buttons_run_actions_on_press_only() -> None:
    pad, mount = controller()
    pad.on_button("BTN_EAST", pressed=False)
    pad.on_button("BTN_EAST", pressed=True)
    pad.on_button("BTN_WEST", pressed=True)
    assert mount.names() == ["abort", "goto_home"]


def test_button_watcher_fires_once_per_debounced_press() -> None:
    presses: list[str] = []
    level = {"value": False}
    watcher = ButtonWatcher(lambda: level["value"], debounce_seconds=0.05,
                            on_press=lambda: presses.append("press"))
    for t, value in [(0.00, False), (0.01, True), (0.02, False), (0.10, True),
                     (0.13, True), (0.16, True), (0.20, True), (0.30, False), (0.40, False)]:
        level["value"] = value
        watcher.poll(t)
    assert presses == ["press"]


async def test_park_and_shutdown_waits_for_park_then_shuts_down() -> None:
    mount = FakeMount()
    mount.update(state=MountState.PARKING)
    shutdowns: list[bool] = []

    async def shutdown() -> None:
        shutdowns.append(True)

    async def finish_parking() -> None:
        mount.update(state=MountState.PARKED, at_park=True)

    import asyncio

    task = asyncio.create_task(
        run_action("park_and_shutdown", mount.as_service(), shutdown, poll_interval=0.01)
    )
    await asyncio.sleep(0.03)
    assert shutdowns == []
    await finish_parking()
    await asyncio.wait_for(task, 1)
    assert mount.names() == ["park"]
    assert shutdowns == [True]


@pytest.mark.parametrize(
    ("changes", "at_times", "expected"),
    [
        ({"state": MountState.PARKED, "tracking": False}, [0.0, 0.5, 0.9], [True, True, True]),
        ({"state": MountState.IDLE, "tracking": False}, [0.0, 0.5], [False, False]),
        ({"state": MountState.TRACKING}, [0.1, 0.6], [True, False]),
        ({"state": MountState.SLEWING}, [0.05, 0.15], [True, False]),
        ({"last_error": "past meridian limit (west)"}, [0.02, 0.07], [True, False]),
    ],
)
def test_led_patterns(changes: dict[str, object], at_times: list[float],
                      expected: list[bool]) -> None:
    status = replace(default_status(), **changes)  # type: ignore[arg-type]
    assert [led_is_on(status, t) for t in at_times] == expected
