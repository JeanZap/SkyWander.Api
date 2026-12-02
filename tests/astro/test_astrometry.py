from datetime import UTC, datetime, timedelta

import erfa
import pytest

from skywander.astro.astrometry import ErfaAstrometry
from skywander.astro.clock import FakeClock
from skywander.astro.site import Site
from skywander.domain.angles import angular_distance
from skywander.domain.coordinates import EquatorialCoordinate, HourAngleCoordinate

SITE = Site(latitude=-20.3367, longitude=-40.3351, elevation=6.0)
WHEN = datetime(2026, 12, 2, 23, 30, tzinfo=UTC)
VEGA = EquatorialCoordinate(ra=279.23473479, dec=38.78368896)
ARCSEC = 1 / 3600


@pytest.mark.parametrize("dec", [-60.0, 0.0, 15.0])
def test_icrs_observed_round_trip(dec: float) -> None:
    astro = ErfaAstrometry(SITE)
    lst = astro.local_sidereal_time(WHEN)
    target = EquatorialCoordinate(ra=(lst - 20.0) % 360, dec=dec)
    observed = astro.icrs_to_observed(target, WHEN)
    back = astro.observed_to_icrs(HourAngleCoordinate(observed.ha, observed.dec), WHEN)
    assert abs(angular_distance(back.ra, target.ra)) < ARCSEC
    assert back.dec == pytest.approx(target.dec, abs=ARCSEC)


def test_observed_hour_angle_matches_sidereal_time_without_refraction() -> None:
    astro = ErfaAstrometry(Site(SITE.latitude, SITE.longitude, SITE.elevation, pressure_hpa=0))
    observed = astro.icrs_to_observed(VEGA, WHEN)
    apparent = astro.icrs_to_jnow(VEGA, WHEN)
    expected_ha = astro.local_sidereal_time(WHEN) - apparent.ra
    assert abs(angular_distance(observed.ha, expected_ha)) < 0.05


def test_refraction_lifts_low_targets() -> None:
    with_air = ErfaAstrometry(SITE)
    vacuum = ErfaAstrometry(Site(SITE.latitude, SITE.longitude, SITE.elevation, pressure_hpa=0))
    lst = with_air.local_sidereal_time(WHEN)
    low = EquatorialCoordinate(ra=(lst - 80.0) % 360, dec=0.0)
    lifted = with_air.icrs_to_observed(low, WHEN).alt - vacuum.icrs_to_observed(low, WHEN).alt
    assert 0.05 < lifted < 0.5


def test_jnow_precession_since_j2000() -> None:
    astro = ErfaAstrometry(SITE)
    jnow = astro.icrs_to_jnow(EquatorialCoordinate(90.0, 0.0), WHEN)
    assert 0.3 < angular_distance(90.0, jnow.ra) < 0.4


def test_jnow_round_trip() -> None:
    astro = ErfaAstrometry(SITE)
    back = astro.jnow_to_icrs(astro.icrs_to_jnow(VEGA, WHEN), WHEN)
    assert abs(angular_distance(back.ra, VEGA.ra)) < 0.01 * ARCSEC
    assert back.dec == pytest.approx(VEGA.dec, abs=0.01 * ARCSEC)


def test_local_sidereal_time_matches_erfa() -> None:
    astro = ErfaAstrometry(SITE)
    utc1, utc2 = erfa.dtf2d("UTC", 2026, 12, 2, 23, 30, 0.0)
    tt1, tt2 = erfa.taitt(*erfa.utctai(utc1, utc2))
    expected = (erfa.gst06a(utc1, utc2, tt1, tt2) * 180 / 3.141592653589793 + SITE.longitude) % 360
    assert astro.local_sidereal_time(WHEN) == pytest.approx(expected, abs=1e-6)


def test_fake_clock_advances_both_timelines() -> None:
    clock = FakeClock(WHEN)
    clock.advance(2.5)
    assert clock.utc() == WHEN + timedelta(seconds=2.5)
    assert clock.monotonic() == pytest.approx(2.5)
