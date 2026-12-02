"""Physical push buttons on GPIO (e.g. go home, park and power off)."""

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from skywander.application.service import MountService
from skywander.application.status import MountState
from skywander.domain.errors import MountError
from skywander.motion.sense import Debouncer

log = logging.getLogger(__name__)

POLL_SECONDS = 0.01
ACTIONS = ("goto_home", "park", "park_and_shutdown", "abort", "toggle_tracking")
Shutdown = Callable[[], Awaitable[None]]


class ButtonWatcher:
    """Calls `on_press` once for every debounced press (inactive -> active edge)."""

    def __init__(self, read: Callable[[], bool], debounce_seconds: float,
                 on_press: Callable[[], None]) -> None:
        self._read = read
        self._debouncer = Debouncer(debounce_seconds)
        self._on_press = on_press
        self._pressed = False

    def poll(self, now: float) -> None:
        pressed = self._debouncer.update(self._read(), now)
        if pressed and not self._pressed:
            self._on_press()
        self._pressed = pressed


async def system_shutdown() -> None:
    process = await asyncio.create_subprocess_exec("systemctl", "poweroff")
    await process.wait()


async def run_action(action: str, mount: MountService, shutdown: Shutdown = system_shutdown,
                     poll_interval: float = 0.5) -> None:
    try:
        if action == "goto_home":
            mount.goto_home()
        elif action == "park":
            mount.park()
        elif action == "abort":
            mount.abort()
        elif action == "toggle_tracking":
            mount.set_tracking(not mount.status().tracking)
        elif action == "park_and_shutdown":
            mount.park()
            while (state := mount.status().state) is MountState.PARKING:
                await asyncio.sleep(poll_interval)
            if state is MountState.PARKED:
                log.info("parked; powering off")
                await shutdown()
            else:
                log.warning("park did not complete (%s); not powering off", state.value)
    except MountError as error:
        log.warning("button action %s refused: %s", action, error)


class ButtonFrontend:
    name = "button"

    def __init__(self, buttons: list[Mapping[str, Any]]) -> None:
        for button in buttons:
            if button.get("action") not in ACTIONS:
                raise ValueError(f"button action must be one of {ACTIONS}")
            if "pin" not in button:
                raise ValueError("every button needs a pin")
        self._buttons = buttons
        self._task: asyncio.Task[None] | None = None
        self._inputs: list[Any] = []
        self._running: set[asyncio.Task[None]] = set()

    async def start(self, mount: MountService) -> None:
        from skywander.gpio_pins import DigitalInput

        watchers = []
        for button in self._buttons:
            pin = DigitalInput(int(button["pin"]), bool(button.get("active_low", True)))
            self._inputs.append(pin)
            action = str(button["action"])
            watchers.append(ButtonWatcher(
                pin.is_active, float(button.get("debounce_ms", 50)) / 1000.0,
                lambda action=action: self._launch(run_action(action, mount)),  # type: ignore[misc]
            ))
        self._task = asyncio.create_task(self._poll(watchers))

    def _launch(self, coroutine: Awaitable[None]) -> None:
        task: asyncio.Task[None] = asyncio.ensure_future(coroutine)
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    async def _poll(self, watchers: list[ButtonWatcher]) -> None:
        while True:
            now = time.monotonic()
            for watcher in watchers:
                watcher.poll(now)
            await asyncio.sleep(POLL_SECONDS)

    async def stop(self) -> None:
        for task in [self._task, *self._running]:
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        for pin in self._inputs:
            pin.close()


def create(settings: Mapping[str, Any]) -> ButtonFrontend:
    return ButtonFrontend(list(settings.get("buttons", [])))
