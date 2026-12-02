"""Thin wrapper over lgpio for simple digital inputs and outputs (Raspberry Pi 3/4/5, Zero 2 W)."""

from typing import Any

_chips: dict[int, int] = {}


def _lgpio() -> Any:
    try:
        import lgpio
    except ImportError as error:  # pragma: no cover - only on machines without lgpio
        raise RuntimeError("lgpio is not installed; install skywander[pi] on the Raspberry Pi")\
            from error
    return lgpio


def open_chip(chip: int = 0) -> int:
    if chip not in _chips:
        _chips[chip] = _lgpio().gpiochip_open(chip)
    return _chips[chip]


class DigitalInput:
    def __init__(self, pin: int, active_low: bool = True, chip: int = 0) -> None:
        lg = _lgpio()
        self._lg = lg
        self._handle = open_chip(chip)
        self._pin = pin
        self._active_low = active_low
        flags = lg.SET_PULL_UP if active_low else lg.SET_PULL_DOWN
        lg.gpio_claim_input(self._handle, pin, flags)

    def is_active(self) -> bool:
        level = bool(self._lg.gpio_read(self._handle, self._pin))
        return not level if self._active_low else level

    def close(self) -> None:
        self._lg.gpio_free(self._handle, self._pin)


class DigitalOutput:
    def __init__(self, pin: int, active_high: bool = True, initial: bool = False,
                 chip: int = 0) -> None:
        lg = _lgpio()
        self._lg = lg
        self._handle = open_chip(chip)
        self._pin = pin
        self._active_high = active_high
        lg.gpio_claim_output(self._handle, pin, self._level(initial))

    def _level(self, active: bool) -> int:
        return int(active == self._active_high)

    def set(self, active: bool) -> None:
        self._lg.gpio_write(self._handle, self._pin, self._level(active))

    def close(self) -> None:
        self.set(False)
        self._lg.gpio_free(self._handle, self._pin)
