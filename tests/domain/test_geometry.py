import pytest

from skywander.domain.coordinates import AxisAngles, HourAngleCoordinate
from skywander.domain.geometry import GemGeometry
from skywander.domain.pier import PierSide
from skywander.domain.pointing_model import ModelTerms, PointingModel

NORTH = GemGeometry(latitude=45.0)
SOUTH = GemGeometry(latitude=-20.3367)


def assert_axes(actual: AxisAngles, expected: AxisAngles) -> None:
    assert actual.axis1 == pytest.approx(expected.axis1)
    assert actual.axis2 == pytest.approx(expected.axis2)


@pytest.mark.parametrize("geometry", [NORTH, SOUTH])
@pytest.mark.parametrize("side", [PierSide.EAST, PierSide.WEST])
@pytest.mark.parametrize(("ha", "dec"), [(30.0, 10.0), (-120.0, -45.0), (0.0, 80.0)])
def test_axes_round_trip(geometry: GemGeometry, side: PierSide, ha: float, dec: float) -> None:
    axes = geometry.to_axes(HourAngleCoordinate(ha, dec), side)
    position, found_side = geometry.from_axes(axes, last_side=None)
    assert found_side is side
    assert position.ha == pytest.approx(ha)
    assert position.dec == pytest.approx(dec)


def test_west_side_follows_onstep_convention_north() -> None:
    assert_axes(NORTH.to_axes(HourAngleCoordinate(30, 10), PierSide.WEST), AxisAngles(210, 170))


def test_west_side_follows_onstep_convention_south() -> None:
    assert_axes(SOUTH.to_axes(HourAngleCoordinate(30, 10), PierSide.WEST), AxisAngles(210, -190))


def test_east_side_is_identity() -> None:
    assert_axes(SOUTH.to_axes(HourAngleCoordinate(90, -90), PierSide.EAST), AxisAngles(90, -90))


def test_pole_keeps_last_pier_side() -> None:
    _, side = SOUTH.from_axes(AxisAngles(90, -90), last_side=PierSide.WEST)
    assert side is PierSide.WEST


def test_altitude_on_meridian_equals_colatitude_offset() -> None:
    assert SOUTH.altitude(HourAngleCoordinate(0, -20.3367)) == pytest.approx(90)
    assert NORTH.altitude(HourAngleCoordinate(0, 0)) == pytest.approx(45)


def test_horizontal_azimuth_is_measured_from_north_through_east() -> None:
    east_point = NORTH.horizontal(HourAngleCoordinate(-90, 0))
    assert east_point.alt == pytest.approx(0, abs=1e-9)
    assert east_point.az == pytest.approx(90)


@pytest.mark.parametrize("side", [PierSide.EAST, PierSide.WEST])
@pytest.mark.parametrize(("ha", "dec"), [(30.0, 10.0), (-120.0, -45.0), (-40.0, -70.0)])
def test_axes_round_trip_with_pointing_model(side: PierSide, ha: float, dec: float) -> None:
    terms = ModelTerms(ih=200, id=-150, pz=600, pa=-400, do=120, pd=30, df=-20, tf=15)
    geometry = GemGeometry(SOUTH.latitude, model=PointingModel(terms, SOUTH.latitude))
    axes = geometry.to_axes(HourAngleCoordinate(ha, dec), side)
    raw = SOUTH.to_axes(HourAngleCoordinate(ha, dec), side)
    assert abs(axes.axis1 - raw.axis1) > 0.01  # the model moved the axes
    position, found_side = geometry.from_axes(axes, last_side=None)
    assert found_side is side
    assert position.ha == pytest.approx(ha, abs=0.5 / 3600)
    assert position.dec == pytest.approx(dec, abs=0.5 / 3600)
