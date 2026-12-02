"""Coordinate value objects. All angles in degrees."""

from dataclasses import dataclass


@dataclass(frozen=True)
class EquatorialCoordinate:
    """Right ascension and declination (RA in degrees, not hours)."""

    ra: float
    dec: float


@dataclass(frozen=True)
class HourAngleCoordinate:
    """Hour angle (degrees, positive west of the meridian) and declination."""

    ha: float
    dec: float


@dataclass(frozen=True)
class HorizontalCoordinate:
    alt: float
    az: float


@dataclass(frozen=True)
class AxisAngles:
    """Instrument coordinates of the two mount axes."""

    axis1: float
    axis2: float
