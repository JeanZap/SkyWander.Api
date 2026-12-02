"""Sky directions to axis rates for a German equatorial mount."""

from skywander.application.status import GuideDirection
from skywander.domain.pier import PierSide


def direction_to_axis_rates(
    direction: GuideDirection, rate: float, side: PierSide
) -> tuple[float, float]:
    """Axis rates (deg/s) that move the pointing `rate` deg/s toward `direction`.

    EAST raises right ascension, so it lowers the hour angle (= axis1 on both sides).
    NORTH raises declination: axis2 follows dec on the EAST side and mirrors it on the WEST.
    """
    if direction is GuideDirection.EAST:
        return (-rate, 0.0)
    if direction is GuideDirection.WEST:
        return (rate, 0.0)
    north = rate if direction is GuideDirection.NORTH else -rate
    return (0.0, north if side is PierSide.EAST else -north)
