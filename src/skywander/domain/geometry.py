"""German equatorial geometry, identical to OnStepX `Transform` (mount <-> instrument)."""

import math
from dataclasses import dataclass

from skywander.domain.angles import normalize_180, normalize_360
from skywander.domain.coordinates import AxisAngles, HorizontalCoordinate, HourAngleCoordinate
from skywander.domain.pier import PierSide


@dataclass(frozen=True)
class GemGeometry:
    latitude: float
    pole_tolerance: float = 1.0 / 3600.0

    @property
    def is_south(self) -> bool:
        return self.latitude < 0

    @property
    def pole(self) -> float:
        """Axis2 angle that points at the visible celestial pole."""
        return -90.0 if self.is_south else 90.0

    def to_axes(self, position: HourAngleCoordinate, side: PierSide) -> AxisAngles:
        if side is PierSide.EAST:
            return AxisAngles(position.ha, position.dec)
        return AxisAngles(position.ha + 180.0, 2 * self.pole - position.dec)

    def from_axes(
        self, axes: AxisAngles, last_side: PierSide | None
    ) -> tuple[HourAngleCoordinate, PierSide]:
        axis2 = axes.axis2
        west = axis2 < self.pole if self.is_south else axis2 > self.pole
        if abs(axis2 - self.pole) <= self.pole_tolerance and last_side is not None:
            axis2 = self.pole
            west = last_side is PierSide.WEST
        if not west:
            return HourAngleCoordinate(normalize_180(axes.axis1), axis2), PierSide.EAST
        dec = 2 * self.pole - axis2
        return HourAngleCoordinate(normalize_180(axes.axis1 - 180.0), dec), PierSide.WEST

    def altitude(self, position: HourAngleCoordinate) -> float:
        return self.horizontal(position).alt

    def horizontal(self, position: HourAngleCoordinate) -> HorizontalCoordinate:
        lat, ha, dec = (math.radians(v) for v in (self.latitude, position.ha, position.dec))
        sin_alt = math.sin(lat) * math.sin(dec) + math.cos(lat) * math.cos(dec) * math.cos(ha)
        alt = math.asin(max(-1.0, min(1.0, sin_alt)))
        az = math.atan2(
            -math.cos(dec) * math.sin(ha),
            math.sin(dec) * math.cos(lat) - math.cos(dec) * math.cos(ha) * math.sin(lat),
        )
        return HorizontalCoordinate(math.degrees(alt), normalize_360(math.degrees(az)))
