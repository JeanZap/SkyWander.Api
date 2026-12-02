import pytest
from helpers.rig import ARCSEC, Rig

from skywander.application.motion_rates import direction_to_axis_rates
from skywander.application.status import GuideDirection, PositionTrust, TrackingRate
from skywander.domain.angles import angular_distance
from skywander.domain.coordinates import EquatorialCoordinate
from skywander.domain.errors import NotTrusted, OutsideLimits
from skywander.domain.pier import PierSide


def separation_arcsec(a: EquatorialCoordinate, b: EquatorialCoordinate) -> float:
    return max(abs(angular_distance(a.ra, b.ra)), abs(a.dec - b.dec)) * 3600


def test_new_service_does_not_trust_its_position(rig: Rig) -> None:
    assert rig.service.status().trust is PositionTrust.UNKNOWN
    with pytest.raises(NotTrusted):
        rig.service.set_tracking(True)


def test_sync_near_pole_is_rejected(rig: Rig) -> None:
    with pytest.raises(OutsideLimits):
        rig.service.sync(rig.sky(ha=0, dec=-87.0))


def test_sync_establishes_position(rig: Rig) -> None:
    target = rig.sky(ha=20, dec=-30)
    rig.service.sync(target)
    status = rig.service.status()
    assert status.trust is PositionTrust.TRUSTED
    assert status.pier_side is PierSide.EAST
    assert separation_arcsec(status.icrs, target) < 5


def test_tracking_holds_target_for_ten_minutes(rig: Rig) -> None:
    target = rig.sky(ha=-30, dec=-40)
    rig.service.sync(target)
    rig.service.set_tracking(True)
    rig.run(600)
    assert separation_arcsec(rig.service.status().icrs, target) < 30


def test_without_tracking_the_sky_drifts(rig: Rig) -> None:
    target = rig.sky(ha=-30, dec=0)
    rig.service.sync(target)
    rig.run(600)
    drift = angular_distance(target.ra, rig.service.status().icrs.ra)
    assert drift == pytest.approx(600 * 15.041 / 3600, abs=0.02)


def test_lunar_rate_drifts_east_against_stars(rig: Rig) -> None:
    target = rig.sky(ha=-30, dec=-20)
    rig.service.sync(target)
    rig.service.set_tracking(True)
    rig.service.set_tracking_rate(TrackingRate.LUNAR)
    rig.run(600)
    drift = angular_distance(target.ra, rig.service.status().icrs.ra) * 3600
    assert drift == pytest.approx(600 * (15.041067 - 14.685), abs=30)


@pytest.mark.parametrize("ha", [30.0, -30.0])
def test_manual_north_raises_declination_on_both_pier_sides(rig: Rig, ha: float) -> None:
    rig.service.sync(rig.sky(ha=ha, dec=-30))
    rig.service.set_tracking(True)
    start = rig.service.status().icrs.dec
    rig.service.move_direction(GuideDirection.NORTH, 1.0)
    rig.run(2.0)
    rig.service.move_direction(GuideDirection.NORTH, 0.0)
    rig.run(2.0)
    assert rig.service.status().icrs.dec - start == pytest.approx(2.0, abs=0.02)


def test_tracking_resumes_on_new_position_after_manual_motion(rig: Rig) -> None:
    rig.service.sync(rig.sky(ha=-20, dec=-30))
    rig.service.set_tracking(True)
    rig.service.move_direction(GuideDirection.WEST, 1.0)
    rig.run(1.0)
    rig.service.move_direction(GuideDirection.WEST, 0.0)
    rig.run(2.0)
    settled = rig.service.status().icrs
    rig.run(120)
    assert separation_arcsec(rig.service.status().icrs, settled) < 10


def test_pulse_guide_east_moves_ra_by_guide_rate(rig: Rig) -> None:
    target = rig.sky(ha=-30, dec=-10)
    rig.service.sync(target)
    rig.service.set_tracking(True)
    rig.run(1.0)
    before = rig.service.status().icrs.ra
    rig.service.pulse_guide(GuideDirection.EAST, 1000)
    assert rig.service.status().pulse_guiding
    rig.run(3.0)
    assert not rig.service.status().pulse_guiding
    moved = angular_distance(before, rig.service.status().icrs.ra) * 3600
    assert moved == pytest.approx(0.5 * 15.041, abs=4)


def test_direction_rates_follow_pier_side() -> None:
    assert direction_to_axis_rates(GuideDirection.NORTH, 1.0, PierSide.EAST) == (0.0, 1.0)
    assert direction_to_axis_rates(GuideDirection.NORTH, 1.0, PierSide.WEST) == (0.0, -1.0)
    assert direction_to_axis_rates(GuideDirection.EAST, 1.0, PierSide.WEST) == (-1.0, 0.0)
    assert direction_to_axis_rates(GuideDirection.WEST, 1.0, PierSide.EAST) == (1.0, 0.0)


def test_status_reports_consistent_frames(rig: Rig) -> None:
    target = rig.sky(ha=10, dec=-25)
    rig.service.sync(target)
    status = rig.service.status()
    assert separation_arcsec(
        rig.astrometry.jnow_to_icrs(status.jnow, rig.clock.utc()), status.icrs
    ) < 1
    assert status.observed.ha == pytest.approx(10, abs=5 * ARCSEC)


def test_site_update_cannot_switch_hemisphere(rig: Rig) -> None:
    from skywander.astro.site import Site
    from skywander.domain.errors import InvalidRequest

    with pytest.raises(InvalidRequest):
        rig.service.set_site(Site(latitude=45.0, longitude=-40.0))
    rig.service.set_site(Site(latitude=-21.0, longitude=-40.0))
    assert rig.service.site.latitude == -21.0
