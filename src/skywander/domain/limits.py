"""Software limits, following OnStepX `Limits` (defaults included)."""

from dataclasses import dataclass
from enum import Enum

from skywander.domain.coordinates import AxisAngles, HourAngleCoordinate
from skywander.domain.errors import OutsideLimits
from skywander.domain.geometry import GemGeometry
from skywander.domain.pier import PierSide


@dataclass(frozen=True)
class MountLimits:
    min_altitude: float = -10.0
    max_altitude: float = 90.0
    meridian_east: float = 15.0
    meridian_west: float = 15.0
    dec_min: float = -90.0
    dec_max: float = 90.0
    axis1_min: float = -180.0
    axis1_max: float = 180.0


class LimitViolation(Enum):
    ALTITUDE_MIN = "below horizon limit"
    ALTITUDE_MAX = "above overhead limit"
    MERIDIAN_EAST = "past meridian limit (east)"
    MERIDIAN_WEST = "past meridian limit (west)"
    DEC_MIN = "below declination limit"
    DEC_MAX = "above declination limit"
    AXIS1_MIN = "axis1 minimum limit"
    AXIS1_MAX = "axis1 maximum limit"


class LimitPolicy:
    def __init__(self, limits: MountLimits, geometry: GemGeometry) -> None:
        self.limits = limits
        self.geometry = geometry

    def _window(self, side: PierSide) -> tuple[float, float]:
        lim = self.limits
        if side is PierSide.EAST:
            return max(lim.axis1_min, -lim.meridian_east), lim.axis1_max
        return lim.axis1_min + 180.0, min(lim.axis1_max, lim.meridian_west) + 180.0

    def check_target(self, target: HourAngleCoordinate) -> None:
        """Raise OutsideLimits for altitude or declination limits."""
        lim = self.limits
        altitude = self.geometry.altitude(target)
        if altitude < lim.min_altitude:
            raise OutsideLimits("below horizon limit")
        if lim.max_altitude < 90.0 and altitude > lim.max_altitude:
            raise OutsideLimits("above overhead limit")
        if not lim.dec_min <= target.dec <= lim.dec_max:
            raise OutsideLimits("outside declination limits")

    def reachable_axes(
        self, target: HourAngleCoordinate, current_axis1: float
    ) -> dict[PierSide, AxisAngles]:
        """Axes of each pier side that can reach `target`; axis1 normalized like OnStepX."""
        self.check_target(target)
        reachable: dict[PierSide, AxisAngles] = {}
        for side in PierSide:
            axes = self.geometry.to_axes(target, side)
            low, high = self._window(side)
            inside = [
                axes.axis1 + turn
                for turn in (0.0, 360.0, -360.0)
                if low <= axes.axis1 + turn <= high
            ]
            if inside:
                best = min(inside, key=lambda a1: abs(a1 - current_axis1))
                reachable[side] = AxisAngles(best, axes.axis2)
        if not reachable:
            raise OutsideLimits("outside meridian limits")
        return reachable

    def violations(
        self, position: HourAngleCoordinate, side: PierSide, axes: AxisAngles
    ) -> frozenset[LimitViolation]:
        lim = self.limits
        found: set[LimitViolation] = set()
        altitude = self.geometry.altitude(position)
        if altitude < lim.min_altitude:
            found.add(LimitViolation.ALTITUDE_MIN)
        if lim.max_altitude < 90.0 and altitude > lim.max_altitude:
            found.add(LimitViolation.ALTITUDE_MAX)
        if position.dec < lim.dec_min:
            found.add(LimitViolation.DEC_MIN)
        if position.dec > lim.dec_max:
            found.add(LimitViolation.DEC_MAX)
        # unwrapped hour angle of the axis (avoids the +-180 wrap of `position.ha`)
        hour_angle = axes.axis1 if side is PierSide.EAST else axes.axis1 - 180.0
        if side is PierSide.EAST and hour_angle < -lim.meridian_east:
            found.add(LimitViolation.MERIDIAN_EAST)
        if side is PierSide.WEST and hour_angle > lim.meridian_west:
            found.add(LimitViolation.MERIDIAN_WEST)
        if hour_angle < lim.axis1_min:
            found.add(LimitViolation.AXIS1_MIN)
        if hour_angle > lim.axis1_max:
            found.add(LimitViolation.AXIS1_MAX)
        return frozenset(found)
