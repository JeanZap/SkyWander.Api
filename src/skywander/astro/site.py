"""Observing site."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Site:
    """Longitude is east-positive. A pressure of 0 disables refraction."""

    latitude: float
    longitude: float
    elevation: float = 0.0
    pressure_hpa: float = 1013.25
    temperature_c: float = 15.0
    relative_humidity: float = 0.5
