"""Conversions between catalogue (ICRS/J2000), apparent (JNow) and observed positions."""

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import erfa

from skywander.astro.site import Site
from skywander.domain.angles import normalize_180, normalize_360
from skywander.domain.coordinates import EquatorialCoordinate, HourAngleCoordinate

_WAVELENGTH_MICRONS = 0.55
_DUT1 = 0.0  # UT1-UTC is below one second; ignoring it costs < 15 arcsec of hour angle.


@dataclass(frozen=True)
class ObservedPosition:
    """Topocentric observed place, refraction included. Degrees."""

    ha: float
    dec: float
    alt: float
    az: float


class Astrometry(Protocol):
    @property
    def site(self) -> Site: ...

    def set_site(self, site: Site) -> None: ...

    def icrs_to_observed(self, coord: EquatorialCoordinate, when: datetime) -> ObservedPosition: ...

    def observed_to_icrs(
        self, position: HourAngleCoordinate, when: datetime
    ) -> EquatorialCoordinate: ...

    def icrs_to_jnow(self, coord: EquatorialCoordinate, when: datetime) -> EquatorialCoordinate: ...

    def jnow_to_icrs(self, coord: EquatorialCoordinate, when: datetime) -> EquatorialCoordinate: ...

    def local_sidereal_time(self, when: datetime) -> float: ...


def _utc_julian(when: datetime) -> tuple[float, float]:
    seconds = when.second + when.microsecond / 1e6
    utc1, utc2 = erfa.dtf2d(
        "UTC", when.year, when.month, when.day, when.hour, when.minute, seconds
    )
    return float(utc1), float(utc2)


def _tt_julian(utc1: float, utc2: float) -> tuple[float, float]:
    tai1, tai2 = erfa.utctai(utc1, utc2)
    tt1, tt2 = erfa.taitt(tai1, tai2)
    return float(tt1), float(tt2)


class ErfaAstrometry:
    """IAU 2006/2000A astrometry via ERFA (precession, nutation, aberration, refraction)."""

    def __init__(self, site: Site) -> None:
        self._site = site

    @property
    def site(self) -> Site:
        return self._site

    def set_site(self, site: Site) -> None:
        self._site = site

    def _observer(self) -> tuple[float, ...]:
        s = self._site
        return (
            _DUT1,
            math.radians(s.longitude),
            math.radians(s.latitude),
            s.elevation,
            0.0,
            0.0,
            s.pressure_hpa,
            s.temperature_c,
            s.relative_humidity,
            _WAVELENGTH_MICRONS,
        )

    def icrs_to_observed(self, coord: EquatorialCoordinate, when: datetime) -> ObservedPosition:
        utc1, utc2 = _utc_julian(when)
        azimuth, zenith, hour_angle, dec, _, _ = erfa.atco13(
            math.radians(coord.ra), math.radians(coord.dec), 0.0, 0.0, 0.0, 0.0,
            utc1, utc2, *self._observer(),
        )
        return ObservedPosition(
            ha=normalize_180(math.degrees(hour_angle)),
            dec=math.degrees(dec),
            alt=90.0 - math.degrees(zenith),
            az=normalize_360(math.degrees(azimuth)),
        )

    def observed_to_icrs(
        self, position: HourAngleCoordinate, when: datetime
    ) -> EquatorialCoordinate:
        utc1, utc2 = _utc_julian(when)
        ra, dec = erfa.atoc13(
            "H", math.radians(position.ha), math.radians(position.dec),
            utc1, utc2, *self._observer(),
        )
        return EquatorialCoordinate(normalize_360(math.degrees(ra)), math.degrees(dec))

    def icrs_to_jnow(self, coord: EquatorialCoordinate, when: datetime) -> EquatorialCoordinate:
        tt1, tt2 = _tt_julian(*_utc_julian(when))
        ri, di, eo = erfa.atci13(
            math.radians(coord.ra), math.radians(coord.dec), 0.0, 0.0, 0.0, 0.0, tt1, tt2
        )
        return EquatorialCoordinate(normalize_360(math.degrees(ri - eo)), math.degrees(di))

    def jnow_to_icrs(self, coord: EquatorialCoordinate, when: datetime) -> EquatorialCoordinate:
        tt1, tt2 = _tt_julian(*_utc_julian(when))
        eo = erfa.eo06a(tt1, tt2)
        rc, dc, _ = erfa.atic13(
            math.radians(coord.ra) + eo, math.radians(coord.dec), tt1, tt2
        )
        return EquatorialCoordinate(normalize_360(math.degrees(rc)), math.degrees(dc))

    def local_sidereal_time(self, when: datetime) -> float:
        utc1, utc2 = _utc_julian(when)
        tt1, tt2 = _tt_julian(utc1, utc2)
        gast = erfa.gst06a(utc1, utc2, tt1, tt2)
        return normalize_360(math.degrees(gast) + self._site.longitude)
