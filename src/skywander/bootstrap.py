"""Composition root: builds the mount from configuration and runs it with its frontends."""

import asyncio
import contextlib
import logging
import signal
from dataclasses import dataclass, field

from skywander import plugins
from skywander.application.service import MountService
from skywander.astro.astrometry import ErfaAstrometry
from skywander.astro.clock import Clock
from skywander.config import AXIS_NAMES, AppConfig, StartupMode
from skywander.domain.geometry import GemGeometry
from skywander.domain.limits import LimitPolicy
from skywander.motion.axis import Axis
from skywander.motion.driver import AxisDriver
from skywander.persistence.store import JsonModelStore, JsonStateStore, ModelStore, StateStore

log = logging.getLogger(__name__)


@dataclass
class Application:
    service: MountService
    frontends: list[plugins.Frontend]
    drivers: list[AxisDriver]
    startup_mode: StartupMode
    _stop: asyncio.Event = field(default_factory=asyncio.Event)

    def request_stop(self) -> None:
        self._stop.set()

    def _install_signal_handlers(self) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError, RuntimeError):
                loop.add_signal_handler(sig, self.request_stop)

    async def run(self) -> None:
        self._install_signal_handlers()
        self.service.startup(self.startup_mode)
        control = asyncio.create_task(self.service.run(), name="mount-control")
        started: list[plugins.Frontend] = []
        try:
            for frontend in self.frontends:
                await frontend.start(self.service)
                started.append(frontend)
                log.info("frontend %s started", frontend.name)
            await self._stop.wait()
        finally:
            for frontend in reversed(started):
                try:
                    await frontend.stop()
                except Exception:
                    log.exception("frontend %s failed to stop", frontend.name)
            self.service.abort()
            control.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await control
            for driver in self.drivers:
                driver.close()


def build_axes(config: AppConfig, clock: Clock) -> tuple[list[Axis], list[AxisDriver]]:
    axes: list[Axis] = []
    drivers: list[AxisDriver] = []
    for name in AXIS_NAMES:
        settings = config.axes[name]
        factory = plugins.driver_factory(settings.driver)
        driver = factory(settings.driver_options, settings.axis, clock)
        drivers.append(driver)
        axes.append(Axis(driver, settings.axis))
    return axes, drivers


def build(
    config: AppConfig,
    clock: Clock,
    store: StateStore | None = None,
    model_store: ModelStore | None = None,
) -> Application:
    frontend_factories = {name: plugins.frontend_factory(name) for name in config.frontends}
    axes, drivers = build_axes(config, clock)
    astrometry = ErfaAstrometry(config.site)
    service = MountService(
        axis1=axes[0],
        axis2=axes[1],
        astrometry=astrometry,
        clock=clock,
        limits=LimitPolicy(config.limits, GemGeometry(config.site.latitude)),
        store=store or JsonStateStore(config.state_path),
        config=config.mount,
        model_store=model_store
        or JsonModelStore(config.state_path.with_name("pointing_model.json")),
    )
    frontends = [
        factory(config.frontends[name]) for name, factory in frontend_factories.items()
    ]
    return Application(service, frontends, drivers, config.startup_mode)
