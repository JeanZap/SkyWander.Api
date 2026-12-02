"""Horizon-avoidance waypoint for pier flips (port of OnStepX `Goto::waypoint`)."""

from skywander.domain.coordinates import HourAngleCoordinate
from skywander.domain.pier import PierSide

VERY_LOW_ALTITUDE_DEG = 10.0
LOW_ALTITUDE_DEG = 20.0
MAX_LATITUDE_DEG = 45.0


def avoidance_waypoint(
    current: HourAngleCoordinate,
    altitude: float,
    side: PierSide,
    start_ha: float,
    latitude: float,
    home: HourAngleCoordinate,
) -> HourAngleCoordinate | None:
    """Mount-coordinate point (h, pole) to visit before home, or None."""
    if home.ha == 0:
        return None
    west = side is PierSide.WEST
    h120 = 120.0 if west else 60.0
    h135 = 135.0 if west else 45.0
    if altitude < VERY_LOW_ALTITUDE_DEG and abs(start_ha) > 90.0:
        return HourAngleCoordinate(h120, home.dec)
    if altitude < LOW_ALTITUDE_DEG and abs(latitude) < MAX_LATITUDE_DEG:
        near_pole_side = (
            current.dec <= 90.0 - latitude if latitude >= 0 else current.dec >= -90.0 - latitude
        )
        if near_pole_side:
            return HourAngleCoordinate(h135, home.dec)
    return None
