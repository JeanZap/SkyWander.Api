import pytest

from skywander.domain.coordinates import AxisAngles, HourAngleCoordinate
from skywander.domain.errors import OutsideLimits
from skywander.domain.geometry import GemGeometry
from skywander.domain.limits import LimitPolicy, LimitViolation, MountLimits
from skywander.domain.pier import PierSide, PierSidePreference, PierSideSelector

GEOMETRY = GemGeometry(latitude=-20.3367)
POLICY = LimitPolicy(MountLimits(), GEOMETRY)
HOME = AxisAngles(90, -90)


def select(target: HourAngleCoordinate, current: AxisAngles, side: PierSide,
           preference: PierSidePreference = PierSidePreference.BEST,
           at_home: bool = False) -> PierSide:
    reachable = POLICY.reachable_axes(target, current.axis1)
    return PierSideSelector().select(reachable, current, side, preference, at_home, target.ha)


def test_default_limits_follow_onstep() -> None:
    limits = MountLimits()
    assert (limits.min_altitude, limits.max_altitude) == (-10.0, 90.0)
    assert (limits.meridian_east, limits.meridian_west) == (15.0, 15.0)
    assert (limits.dec_min, limits.dec_max) == (-90.0, 90.0)
    assert (limits.axis1_min, limits.axis1_max) == (-180.0, 180.0)


def test_target_below_horizon_is_rejected() -> None:
    below = HourAngleCoordinate(0, 89.0)  # north celestial pole region from the south
    with pytest.raises(OutsideLimits, match="horizon"):
        POLICY.reachable_axes(below, current_axis1=90)


def test_east_target_from_home_goes_west() -> None:
    assert select(HourAngleCoordinate(-30, -20), HOME, PierSide.EAST, at_home=True) is PierSide.WEST


def test_west_target_from_home_goes_east() -> None:
    assert select(HourAngleCoordinate(30, -20), HOME, PierSide.EAST, at_home=True) is PierSide.EAST


def test_best_keeps_side_within_meridian_overshoot() -> None:
    current = AxisAngles(20, -20)
    assert select(HourAngleCoordinate(-10, -20), current, PierSide.EAST) is PierSide.EAST


def test_best_switches_when_current_side_cannot_reach() -> None:
    current = AxisAngles(20, -20)
    assert select(HourAngleCoordinate(-60, -20), current, PierSide.EAST) is PierSide.WEST


def test_only_preference_refuses_other_side() -> None:
    current = AxisAngles(20, -20)
    target = HourAngleCoordinate(-60, -20)
    reachable = POLICY.reachable_axes(target, current.axis1)
    with pytest.raises(OutsideLimits):
        PierSideSelector().select(reachable, current, PierSide.EAST,
                                  PierSidePreference.EAST_ONLY, False, target.ha)


def test_reachable_west_axis1_stays_within_window() -> None:
    reachable = POLICY.reachable_axes(HourAngleCoordinate(-170, -60), current_axis1=90)
    assert 0 <= reachable[PierSide.WEST].axis1 <= 195


def test_violation_when_west_side_tracks_past_meridian() -> None:
    position = HourAngleCoordinate(20, -20)
    axes = GEOMETRY.to_axes(position, PierSide.WEST)
    assert LimitViolation.MERIDIAN_WEST in POLICY.violations(position, PierSide.WEST, axes)


def test_no_violation_at_home() -> None:
    position, side = GEOMETRY.from_axes(HOME, last_side=PierSide.EAST)
    assert POLICY.violations(position, side, HOME) == frozenset()


def test_violation_below_horizon() -> None:
    position = HourAngleCoordinate(90, 60)
    axes = GEOMETRY.to_axes(position, PierSide.EAST)
    assert LimitViolation.ALTITUDE_MIN in POLICY.violations(position, PierSide.EAST, axes)
