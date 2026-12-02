"""Status LED: solid = parked, slow blink = tracking, fast blink = slewing, flicker = error."""

import asyncio
import contextlib
from collections.abc import Mapping
from typing import Any

from skywander.application.service import MountService
from skywander.application.status import MountState, MountStatus

UPDATE_SECONDS = 0.02


def _blink(period: float, t: float) -> bool:
    return (t % period) < period / 2


def led_is_on(status: MountStatus, t: float) -> bool:
    """LED level at time `t` (seconds) for a mount status."""
    if status.last_error:
        return _blink(0.1, t)
    if status.state is MountState.PARKED:
        return True
    if status.state in (MountState.SLEWING, MountState.PARKING):
        return _blink(0.2, t)
    if status.tracking:
        return _blink(1.0, t)
    return False


class LedFrontend:
    name = "led"

    def __init__(self, pin: int, active_high: bool = True) -> None:
        self._pin = pin
        self._active_high = active_high
        self._task: asyncio.Task[None] | None = None
        self._output: Any = None

    async def start(self, mount: MountService) -> None:
        from skywander.gpio_pins import DigitalOutput

        self._output = DigitalOutput(self._pin, self._active_high)
        self._task = asyncio.create_task(self._run(mount))

    async def _run(self, mount: MountService) -> None:
        loop = asyncio.get_running_loop()
        status = mount.status()
        refreshed = loop.time()
        while True:
            now = loop.time()
            if now - refreshed > 0.5:
                status, refreshed = mount.status(), now
            self._output.set(led_is_on(status, now))
            await asyncio.sleep(UPDATE_SECONDS)

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        if self._output is not None:
            self._output.close()


def create(settings: Mapping[str, Any]) -> LedFrontend:
    return LedFrontend(int(settings["pin"]), bool(settings.get("active_high", True)))
