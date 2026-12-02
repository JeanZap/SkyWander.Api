"""Gamepad frontend (Linux evdev): wired or wireless controllers, reconnects automatically."""

import asyncio
import contextlib
import logging
from collections.abc import Mapping
from typing import Any

from skywander.adapters.gamepad.controller import GamepadController, StickAxis
from skywander.application.service import MountService

log = logging.getLogger(__name__)
RECONNECT_SECONDS = 2.0


def _find_device(evdev: Any, path: str | None) -> Any:
    if path:
        return evdev.InputDevice(path)
    for candidate in evdev.list_devices():
        device = evdev.InputDevice(candidate)
        capabilities = device.capabilities()
        keys = capabilities.get(evdev.ecodes.EV_KEY, [])
        axes = [code for code, _ in capabilities.get(evdev.ecodes.EV_ABS, [])]
        if evdev.ecodes.ABS_X in axes and evdev.ecodes.BTN_SOUTH in keys:
            return device
        device.close()
    return None


def _normalize(value: int, info: Any) -> float:
    span = info.max - info.min
    return 0.0 if span == 0 else (2.0 * (value - info.min) / span) - 1.0


class GamepadFrontend:
    name = "gamepad"

    def __init__(self, settings: Mapping[str, Any]) -> None:
        self._settings = dict(settings)
        self._task: asyncio.Task[None] | None = None

    async def start(self, mount: MountService) -> None:
        controller = GamepadController(
            mount,
            buttons=self._settings.get("buttons", {"BTN_SOUTH": "toggle_manual"}),
            max_rate_deg_s=float(self._settings.get("max_rate_deg_s", 2.0)),
            deadzone=float(self._settings.get("deadzone", 0.12)),
            release_manual_to_home=mount.config.release_manual_to_home,
        )
        self._task = asyncio.create_task(self._run(controller))

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _run(self, controller: GamepadController) -> None:
        try:
            import evdev
        except ImportError:
            log.error("gamepad disabled: evdev not installed (pip install skywander[gamepad])")
            return
        while True:
            device = _find_device(evdev, self._settings.get("device"))
            if device is None:
                await asyncio.sleep(RECONNECT_SECONDS)
                continue
            log.info("gamepad connected: %s", device.name)
            try:
                await self._read(evdev, device, controller)
            except OSError:
                log.warning("gamepad disconnected")
            finally:
                device.close()
            await asyncio.sleep(RECONNECT_SECONDS)

    @staticmethod
    async def _read(evdev: Any, device: Any, controller: GamepadController) -> None:
        codes = evdev.ecodes
        axis_names: dict[int, StickAxis] = {codes.ABS_X: "x", codes.ABS_Y: "y"}
        infos = {code: device.absinfo(code) for code in axis_names}
        async for event in device.async_read_loop():
            if event.type == codes.EV_ABS and event.code in axis_names:
                value = _normalize(event.value, infos[event.code])
                controller.on_axis(axis_names[event.code], value)
            elif event.type == codes.EV_KEY:
                names = codes.BTN.get(event.code) or codes.KEY.get(event.code)
                for name in names if isinstance(names, list) else [names]:
                    if name:
                        controller.on_button(name, pressed=event.value == 1)


def create(settings: Mapping[str, Any]) -> GamepadFrontend:
    return GamepadFrontend(settings)
