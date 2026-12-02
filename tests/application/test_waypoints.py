from helpers.rig import Rig, build_rig

from skywander.application.status import MountState
from skywander.application.waypoints import avoidance_waypoint
from skywander.config import MountConfig, StartupMode
from skywander.domain.coordinates import AxisAngles, HourAngleCoordinate
from skywander.domain.limits import MountLimits
from skywander.domain.pier import PierSide, axes_distance
from skywander.domain.pointing_model import ModelTerms
from skywander.persistence.store import MemoryModelStore

SOUTH = -20.3367
HOME_SOUTH = HourAngleCoordinate(90, -90)


def wp(
    altitude: float,
    side: PierSide,
    start_ha: float = 100,
    dec: float = -10,
    latitude: float = SOUTH,
    home: HourAngleCoordinate = HOME_SOUTH,
) -> HourAngleCoordinate | None:
    return avoidance_waypoint(
        HourAngleCoordinate(start_ha, dec), altitude, side, start_ha, latitude, home
    )


def test_very_low_and_far_from_meridian_goes_to_h120() -> None:
    assert wp(5, PierSide.WEST) == HourAngleCoordinate(120, -90)
    assert wp(5, PierSide.EAST) == HourAngleCoordinate(60, -90)


def test_low_near_pole_side_goes_to_h135() -> None:
    assert wp(15, PierSide.WEST, start_ha=30, dec=-30) == HourAngleCoordinate(135, -90)
    assert wp(15, PierSide.EAST, start_ha=30, dec=-30) == HourAngleCoordinate(45, -90)


def test_high_latitude_has_no_h135_waypoint() -> None:
    home = HourAngleCoordinate(90, 90)
    assert wp(15, PierSide.WEST, start_ha=30, dec=40, latitude=50, home=home) is None


def test_high_altitude_has_no_waypoint() -> None:
    assert wp(30, PierSide.WEST) is None


def test_home_at_zero_has_no_waypoint() -> None:
    assert wp(5, PierSide.WEST, home=HourAngleCoordinate(0, -90)) is None


def test_north_site_uses_dec_rule() -> None:
    home = HourAngleCoordinate(90, 90)
    assert wp(15, PierSide.WEST, start_ha=30, dec=30, latitude=30, home=home) == (
        HourAngleCoordinate(135, 90)
    )
    assert wp(15, PierSide.WEST, start_ha=30, dec=70, latitude=30, home=home) is None


def test_flip_passes_through_avoidance_waypoint() -> None:
    rig: Rig = build_rig(limits=MountLimits(min_altitude=-30))
    rig.service.reset_at_home()
    rig.service.goto(rig.sky(ha=95, dec=20))
    rig.run_until(lambda: rig.service.status().state is not MountState.SLEWING, timeout=200)
    assert rig.service.status().pier_side is PierSide.EAST

    waypoint = rig.service.geometry.to_axes(HourAngleCoordinate(60, -90), PierSide.EAST)
    rig.service.goto(rig.sky(ha=-40, dec=-30))
    closest = 999.0
    for _ in range(3000):
        rig.run(0.1)
        axes = rig.service.status().axes
        closest = min(closest, axes_distance(axes, waypoint))
        if rig.service.status().state is not MountState.SLEWING:
            break
    assert closest < 0.5
    status = rig.service.status()
    assert status.pier_side is PierSide.WEST
    assert status.state is MountState.TRACKING


def _low_rig(ha: float, config: MountConfig | None = None) -> Rig:
    rig = build_rig(config=config, limits=MountLimits(min_altitude=-30))
    rig.service.reset_at_home()
    rig.service.goto(rig.sky(ha=ha, dec=20))
    rig.run_until(lambda: rig.service.status().state is not MountState.SLEWING, timeout=300)
    return rig


def _watch(rig: Rig, target: AxisAngles) -> tuple[float, float, float]:
    """Run to the end of the slew; return (closest to target, closest to home, max axis1)."""
    closest, home, peak = 999.0, 999.0, 0.0
    for _ in range(4000):
        rig.run(0.1)
        status = rig.service.status()
        closest = min(closest, axes_distance(status.axes, target))
        home = min(home, axes_distance(status.axes, rig.service.home_axes))
        peak = max(peak, status.axes.axis1)
        if status.state not in (MountState.SLEWING, MountState.PARKING):
            break
    return closest, home, peak


def test_west_start_uses_east_formula_axes() -> None:
    rig = _low_rig(-95)
    assert rig.service.status().pier_side is PierSide.WEST
    rig.service.goto(rig.sky(ha=40, dec=-30))
    closest, _, peak = _watch(rig, AxisAngles(120, -90))
    assert closest < 0.5
    assert peak <= 195
    assert rig.service.status().pier_side is PierSide.EAST


def test_goto_home_passes_through_waypoint() -> None:
    # home off the pole so that going home from the WEST side is a pier flip
    rig = _low_rig(-95, MountConfig(home_axes=AxisAngles(90, -70)))
    assert rig.service.status().pier_side is PierSide.WEST
    rig.service.goto_home()
    closest, _, peak = _watch(rig, AxisAngles(120, -70))
    assert closest < 0.5
    assert peak <= 195


def test_park_passes_through_waypoint() -> None:
    rig = _low_rig(95)
    rig.service.set_park()
    rig.service.goto(rig.sky(ha=-95, dec=20))
    rig.run_until(lambda: rig.service.status().state is not MountState.SLEWING, timeout=300)
    assert rig.service.status().pier_side is PierSide.WEST
    rig.service.park()
    closest, _, _ = _watch(rig, AxisAngles(120, -90))
    assert closest < 0.5
    assert rig.service.status().pier_side is PierSide.EAST


def test_waypoint_disabled_skips_waypoint_and_home_leg() -> None:
    rig = _low_rig(95, MountConfig(meridian_flip_waypoint=False))
    rig.service.goto(rig.sky(ha=-40, dec=-30))
    closest, home, _ = _watch(rig, AxisAngles(60, -90))
    assert closest > 5
    assert home > 5
    assert rig.service.status().pier_side is PierSide.WEST


def _modelled_low_west_rig(home: AxisAngles | None = None) -> Rig:
    """Low on the WEST side with a 1 degree index-error model active."""
    store = MemoryModelStore()
    store.save(ModelTerms(ih=3600))
    rig = build_rig(
        config=MountConfig(home_axes=home), limits=MountLimits(min_altitude=-30),
        model_store=store,
    )
    rig.service.startup(StartupMode.ASSUME_HOME)
    assert rig.service.geometry.model is not None
    rig.service.goto(rig.sky(ha=-95, dec=20))
    rig.run_until(lambda: rig.service.status().state is not MountState.SLEWING, timeout=300)
    assert rig.service.status().pier_side is PierSide.WEST
    return rig


def test_waypoint_uses_raw_mount_axes_with_a_model() -> None:
    """OnStepX places the waypoint in mount coordinates: the model does not move it."""
    rig = _modelled_low_west_rig()
    rig.service.goto(rig.sky(ha=40, dec=-30))
    closest, _, _ = _watch(rig, AxisAngles(120, -90))
    assert closest < 0.01


def test_home_at_zero_skips_waypoint_with_a_model() -> None:
    rig = _modelled_low_west_rig(home=AxisAngles(0, -90))
    rig.service.goto(rig.sky(ha=40, dec=-30))
    closest, home, _ = _watch(rig, AxisAngles(120, -90))
    assert closest > 5
    assert home < 0.01
