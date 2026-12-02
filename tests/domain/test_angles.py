import pytest

from skywander.domain.angles import (
    angular_distance,
    degrees_to_hours,
    format_dms,
    format_hms,
    hours_to_degrees,
    normalize_180,
    normalize_360,
    parse_sexagesimal,
)


def test_normalize_180_wraps_into_half_open_range() -> None:
    assert normalize_180(190) == pytest.approx(-170)
    assert normalize_180(-180) == pytest.approx(180)
    assert normalize_180(180) == pytest.approx(180)


def test_normalize_360_wraps_negative_angles() -> None:
    assert normalize_360(-10) == pytest.approx(350)
    assert normalize_360(360) == pytest.approx(0)


def test_angular_distance_takes_shortest_signed_path() -> None:
    assert angular_distance(350, 10) == pytest.approx(20)
    assert angular_distance(10, 350) == pytest.approx(-20)


def test_hours_degrees_conversion() -> None:
    assert hours_to_degrees(12.5) == pytest.approx(187.5)
    assert degrees_to_hours(187.5) == pytest.approx(12.5)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("-20*20:12", -20.33667),
        ("12:30:00", 12.5),
        ("12:30.5", 12.508333),
        ("+45°30'00", 45.5),
        ("-00:30:00", -0.5),
        ("091*30", 91.5),
    ],
)
def test_parse_sexagesimal(text: str, expected: float) -> None:
    assert parse_sexagesimal(text) == pytest.approx(expected, abs=1e-5)


def test_parse_sexagesimal_rejects_garbage() -> None:
    with pytest.raises(ValueError):
        parse_sexagesimal("xx")


def test_format_hms_high_and_low_precision() -> None:
    assert format_hms(12.5, high_precision=True) == "12:30:00"
    assert format_hms(12.508333, high_precision=False) == "12:30.5"
    assert format_hms(23.99999, high_precision=True) == "00:00:00"


def test_format_dms_high_and_low_precision() -> None:
    assert format_dms(-20.33667, high_precision=True) == "-20*20:12"
    assert format_dms(45.5, high_precision=False) == "+45*30"
