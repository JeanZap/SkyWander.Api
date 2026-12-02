from helpers.rig import Rig, build_rig

from skywander.application.status import MountState
from skywander.application.waypoints import avoidance_waypoint
from skywander.domain.coordinates import HourAngleCoordinate
from skywander.domain.limits import MountLimits
from skywander.domain.pier import PierSide, axes_distance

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
