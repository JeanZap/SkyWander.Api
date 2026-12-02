"""Angle helpers. Every angle in SkyWander is a float in degrees; hours appear only at
protocol borders and are converted here."""

import math
import re

_SEXAGESIMAL = re.compile(
    r"^\s*(?P<sign>[+-])?\s*(?P<a>\d+)"
    r"(?:\s*[:*°ºh\s]\s*(?P<b>\d+(?:\.\d+)?)"
    r"(?:\s*[:'m\s]\s*(?P<c>\d+(?:\.\d+)?))?)?\s*[\"s]?\s*$"
)


def normalize_360(degrees: float) -> float:
    """Wrap into [0, 360)."""
    wrapped = math.fmod(degrees, 360.0)
    if wrapped < 0:
        wrapped += 360.0
    return 0.0 if wrapped >= 360.0 else wrapped


def normalize_180(degrees: float) -> float:
    """Wrap into (-180, 180]."""
    wrapped = normalize_360(degrees)
    return wrapped - 360.0 if wrapped > 180.0 else wrapped


def angular_distance(start: float, end: float) -> float:
    """Shortest signed rotation that takes `start` to `end`."""
    return normalize_180(end - start)


def hours_to_degrees(hours: float) -> float:
    return hours * 15.0


def degrees_to_hours(degrees: float) -> float:
    return degrees / 15.0


def parse_sexagesimal(text: str) -> float:
    """Parse `[+-]A[:*°]B[:']C` (or `A:B.b`) into decimal units of A."""
    match = _SEXAGESIMAL.match(text)
    if match is None:
        raise ValueError(f"not a sexagesimal value: {text!r}")
    value = float(match["a"]) + float(match["b"] or 0) / 60.0 + float(match["c"] or 0) / 3600.0
    return -value if match["sign"] == "-" else value


def _split(value: float, parts_per_unit: int) -> tuple[int, int, int]:
    total = round(abs(value) * parts_per_unit)
    seconds_or_tenths = total % (parts_per_unit // 60)
    minutes = (total // (parts_per_unit // 60)) % 60
    whole = total // parts_per_unit
    return whole, minutes, seconds_or_tenths


def format_hms(hours: float, high_precision: bool) -> str:
    """`HH:MM:SS` (high) or `HH:MM.T` (low), wrapped to [0, 24)."""
    hours = normalize_360(hours_to_degrees(hours)) / 15.0
    if high_precision:
        h, m, s = _split(hours, 3600)
        return f"{h % 24:02d}:{m:02d}:{s:02d}"
    h, m, tenths = _split(hours, 600)
    return f"{h % 24:02d}:{m:02d}.{tenths:d}"


def format_dms(degrees: float, high_precision: bool) -> str:
    """`sDD*MM:SS` (high) or `sDD*MM` (low)."""
    sign = "-" if degrees < 0 else "+"
    if high_precision:
        d, m, s = _split(degrees, 3600)
        return f"{sign}{d:02d}*{m:02d}:{s:02d}"
    d, m = divmod(round(abs(degrees) * 60), 60)
    return f"{sign}{d:02d}*{m:02d}"
