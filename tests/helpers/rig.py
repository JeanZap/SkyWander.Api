from dataclasses import dataclass
from datetime import UTC, datetime

from skywander.application.service import MountService
from skywander.astro.astrometry import ErfaAstrometry
from skywander.astro.clock import FakeClock
from skywander.astro.site import Site
from skywander.config import MountConfig
from skywander.domain.coordinates import EquatorialCoordinate, HourAngleCoordinate
from skywander.domain.geometry import GemGeometry
from skywander.domain.limits import LimitPolicy, MountLimits
from skywander.motion.axis import Axis, AxisConfig
from skywander.motion.simulated import SimulatedDriver
from skywander.persistence.store import (
    MemoryModelStore,
    MemoryStateStore,
    ModelStore,
    StateStore,
)

SITE = Site(latitude=-20.3367, longitude=-40.3351, elevation=6.0)
START = datetime(2026, 12, 2, 23, 0, tzinfo=UTC)
ARCSEC = 1 / 3600


@dataclass
class Rig:
    service: MountService
    clock: FakeClock
    astrometry: ErfaAstrometry
    axis1: Axis
    axis2: Axis
    store: StateStore
    model_store: ModelStore

    def run(self, seconds: float, period: float = 0.1) -> None:
        for _ in range(round(seconds / period)):
            self.clock.advance(period)
            self.service.tick()

    def run_until(self, predicate: object, timeout: float, period: float = 0.1) -> None:
        assert callable(predicate)
        for _ in range(round(timeout / period)):
            if predicate():
                return
            self.clock.advance(period)
            self.service.tick()
        raise AssertionError(f"condition not met within {timeout}s")

    def sky(self, ha: float, dec: float) -> EquatorialCoordinate:
        """ICRS coordinate currently observed at hour angle `ha` and declination `dec`."""
        return self.astrometry.observed_to_icrs(HourAngleCoordinate(ha, dec), self.clock.utc())


def build_rig(
    config: MountConfig | None = None,
    store: StateStore | None = None,
    limits: MountLimits | None = None,
    clock: FakeClock | None = None,
    model_store: ModelStore | None = None,
) -> Rig:
    clock = clock or FakeClock(START)
    axis_config = AxisConfig(microsteps=16)
    spd = axis_config.steps_per_degree

    def make_axis() -> Axis:
        driver = SimulatedDriver(
            clock,
            acceleration=axis_config.acceleration_deg_s2 * spd,
            abort_deceleration=axis_config.abort_deceleration_deg_s2 * spd,
        )
        return Axis(driver, axis_config)

    astrometry = ErfaAstrometry(SITE)
    axis1, axis2 = make_axis(), make_axis()
    store = store or MemoryStateStore()
    model_store = model_store or MemoryModelStore()
    service = MountService(
        axis1=axis1,
        axis2=axis2,
        astrometry=astrometry,
        clock=clock,
        limits=LimitPolicy(limits or MountLimits(), GemGeometry(SITE.latitude)),
        store=store,
        config=config or MountConfig(),
        model_store=model_store,
    )
    return Rig(service, clock, astrometry, axis1, axis2, store, model_store)
