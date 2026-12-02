"""Closed-loop tracking: axis rates that bring the axes to where the target will be."""

from datetime import datetime, timedelta

from skywander.astro.astrometry import Astrometry
from skywander.domain.coordinates import AxisAngles, EquatorialCoordinate, HourAngleCoordinate
from skywander.domain.geometry import GemGeometry
from skywander.domain.pier import PierSide

LOOK_AHEAD_SECONDS = 1.0


def nearest_turn(angle: float, reference: float) -> float:
    """`angle` plus whole turns, as close as possible to `reference`."""
    return angle + 360.0 * round((reference - angle) / 360.0)


def axes_for_target(
    astrometry: Astrometry,
    geometry: GemGeometry,
    target: EquatorialCoordinate,
    side: PierSide,
    when: datetime,
    reference_axis1: float,
) -> AxisAngles:
    observed = astrometry.icrs_to_observed(target, when)
    axes = geometry.to_axes(HourAngleCoordinate(observed.ha, observed.dec), side)
    return AxisAngles(nearest_turn(axes.axis1, reference_axis1), axes.axis2)


class Tracker:
    """OnStepX-style tracking: the rate is the derivative of the full pointing pipeline
    (precession, nutation, aberration, refraction), closed on the actual axis position."""

    def __init__(self, astrometry: Astrometry, geometry: GemGeometry) -> None:
        self.astrometry = astrometry
        self.geometry = geometry

    def rates(
        self,
        target: EquatorialCoordinate,
        side: PierSide,
        current: AxisAngles,
        now: datetime,
    ) -> tuple[float, float]:
        ahead = now + timedelta(seconds=LOOK_AHEAD_SECONDS)
        required = axes_for_target(
            self.astrometry, self.geometry, target, side, ahead, current.axis1
        )
        return (
            (required.axis1 - current.axis1) / LOOK_AHEAD_SECONDS,
            (required.axis2 - current.axis2) / LOOK_AHEAD_SECONDS,
        )
