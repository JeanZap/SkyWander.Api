"""Gamepad behaviour, independent of the input library: stick -> sky motion, buttons -> actions."""

import logging
import math
from collections.abc import Callable, Mapping
from typing import Literal

from skywander.application.service import MountService
from skywander.application.status import GuideDirection
from skywander.domain.errors import MountError

log = logging.getLogger(__name__)

StickAxis = Literal["x", "y"]
# Commanding the mount only when the rate changes by more than this share of the maximum
# avoids flooding it with analog noise (the old pygame listener built up a backlog).
RATE_CHANGE_THRESHOLD = 0.02


class GamepadController:
    def __init__(
        self,
        mount: MountService,
        buttons: Mapping[str, str],
        max_rate_deg_s: float = 2.0,
        deadzone: float = 0.12,
        release_manual_to_home: bool = False,
    ) -> None:
        self._mount = mount
        self._buttons = dict(buttons)
        self._max_rate = max_rate_deg_s
        self._deadzone = deadzone
        self._release_to_home = release_manual_to_home
        self._manual = False
        self._last_rate: dict[StickAxis, float] = {"x": 0.0, "y": 0.0}
        self._actions: dict[str, Callable[[], None]] = {
            "toggle_manual": self._toggle_manual,
            "abort": mount.abort,
            "park": mount.park,
            "goto_home": mount.goto_home,
            "toggle_tracking": lambda: mount.set_tracking(not mount.status().tracking),
        }
        unknown = set(self._buttons.values()) - set(self._actions)
        if unknown:
            raise ValueError(f"unknown gamepad action(s): {sorted(unknown)}")

    @property
    def manual(self) -> bool:
        return self._manual

    def _rate(self, value: float) -> float:
        magnitude = abs(value)
        if magnitude <= self._deadzone:
            return 0.0
        scaled = min(1.0, (magnitude - self._deadzone) / (1.0 - self._deadzone))
        return math.copysign(self._max_rate * scaled**2, value)

    def on_axis(self, axis: StickAxis, value: float) -> None:
        """`value` in -1..1; x positive = right, y positive = down (evdev convention)."""
        if not self._manual:
            return
        rate = self._rate(value)
        if abs(rate - self._last_rate[axis]) < RATE_CHANGE_THRESHOLD * self._max_rate and (
            rate != 0.0 or self._last_rate[axis] == 0.0
        ):
            return
        self._last_rate[axis] = rate
        if axis == "x":
            direction = GuideDirection.WEST if rate >= 0 else GuideDirection.EAST
        else:
            direction = GuideDirection.SOUTH if rate > 0 else GuideDirection.NORTH
        self._safely(lambda: self._mount.move_direction(direction, abs(rate)))

    def on_button(self, code: str, pressed: bool) -> None:
        action = self._buttons.get(code)
        if pressed and action is not None:
            self._safely(self._actions[action])

    def _toggle_manual(self) -> None:
        self._manual = not self._manual
        log.info("gamepad manual mode %s", "on" if self._manual else "off")
        if self._manual:
            return
        self._last_rate = {"x": 0.0, "y": 0.0}
        self._mount.move_direction(GuideDirection.WEST, 0.0)
        self._mount.move_direction(GuideDirection.NORTH, 0.0)
        if self._release_to_home:
            self._mount.goto_home()

    @staticmethod
    def _safely(action: Callable[[], None]) -> None:
        try:
            action()
        except MountError as error:
            log.warning("gamepad command refused: %s", error)
