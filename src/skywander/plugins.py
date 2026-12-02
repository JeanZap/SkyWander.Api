"""Extension points: frontends (connections) and motor drivers.

Built-ins are registered here by import path; third-party packages add their own through
the entry point groups `skywander.frontends` and `skywander.drivers`.
"""

import importlib
from collections.abc import Callable, Mapping
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, Any, Protocol

from skywander.config import ConfigError

if TYPE_CHECKING:
    from skywander.application.service import MountService
    from skywander.astro.clock import Clock
    from skywander.motion.axis import AxisConfig
    from skywander.motion.driver import AxisDriver


class Frontend(Protocol):
    """A way to talk to the mount (protocol server, gamepad, button...)."""

    name: str

    async def start(self, mount: "MountService") -> None: ...

    async def stop(self) -> None: ...


FrontendFactory = Callable[[Mapping[str, Any]], Frontend]
DriverFactory = Callable[[Mapping[str, Any], "AxisConfig", "Clock"], "AxisDriver"]

_frontends: dict[str, FrontendFactory | str] = {
    "stellarium": "skywander.adapters.stellarium:create",
    "lx200": "skywander.adapters.lx200:create",
    "indi": "skywander.adapters.indi:create",
    "alpaca": "skywander.adapters.alpaca:create",
    "gamepad": "skywander.adapters.gamepad:create",
    "button": "skywander.adapters.button:create",
    "led": "skywander.adapters.led:create",
}
_drivers: dict[str, DriverFactory | str] = {
    "simulated": "skywander.motion.simulated:create",
    "gpio": "skywander.motion.gpio:create",
}


def register_frontend(name: str, factory: FrontendFactory) -> None:
    _frontends[name] = factory


def register_driver(name: str, factory: DriverFactory) -> None:
    _drivers[name] = factory


def _resolve(reference: Any) -> Any:
    if not isinstance(reference, str):
        return reference
    module, _, attribute = reference.partition(":")
    return getattr(importlib.import_module(module), attribute)


def _lookup(kind: str, group: str, registry: Mapping[str, Any], name: str) -> Any:
    if name in registry:
        return _resolve(registry[name])
    for entry in entry_points(group=group):
        if entry.name == name:
            return entry.load()
    known = ", ".join(sorted(registry))
    raise ConfigError(f"unknown {kind} '{name}' (known: {known})")


def frontend_factory(name: str) -> FrontendFactory:
    factory: FrontendFactory = _lookup("frontend", "skywander.frontends", _frontends, name)
    return factory


def driver_factory(name: str) -> DriverFactory:
    factory: DriverFactory = _lookup("driver", "skywander.drivers", _drivers, name)
    return factory
