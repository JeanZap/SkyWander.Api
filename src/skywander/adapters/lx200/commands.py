"""Meade LX200 command set (with OnStepX extensions), transport-free.

Coordinates are JNow, as LX200 clients (Stellarium, SkySafari, INDI LX200) expect.
Longitude in LX200 is positive WEST; SkyWander's Site is positive EAST.
"""

import logging
from collections.abc import Callable

from skywander import __version__
from skywander.application.service import MountService
from skywander.application.status import SIDEREAL_ARCSEC_PER_SECOND, GuideDirection, TrackingRate
from skywander.astro.site import Site
from skywander.domain.angles import (
    degrees_to_hours,
    format_dms,
    format_hms,
    hours_to_degrees,
    parse_sexagesimal,
)
from skywander.domain.coordinates import EquatorialCoordinate
from skywander.domain.errors import MountError, OutsideLimits
from skywander.domain.pier import PierSide

log = logging.getLogger(__name__)

ACK = "\x06"
SIDEREAL_DEG_S = SIDEREAL_ARCSEC_PER_SECOND / 3600.0
_DIRECTIONS = {
    "n": GuideDirection.NORTH,
    "s": GuideDirection.SOUTH,
    "e": GuideDirection.EAST,
    "w": GuideDirection.WEST,
}
_TRACKING_RATES = {
    "TQ": TrackingRate.SIDEREAL,
    "TS": TrackingRate.SOLAR,
    "TL": TrackingRate.LUNAR,
    "TK": TrackingRate.KING,
}


class CommandSplitter:
    """Turns a byte stream into `:...#` commands (and the bare ACK byte)."""

    def __init__(self) -> None:
        self._buffer = ""

    def feed(self, data: bytes) -> list[str]:
        self._buffer += data.decode("ascii", errors="ignore")
        commands: list[str] = []
        while self._buffer:
            if self._buffer[0] == ACK:
                commands.append(ACK)
                self._buffer = self._buffer[1:]
                continue
            start = self._buffer.find(":")
            if start < 0:
                self._buffer = ""
                break
            end = self._buffer.find("#", start)
            if end < 0:
                self._buffer = self._buffer[start:]
                break
            commands.append(self._buffer[start : end + 1])
            self._buffer = self._buffer[end + 1 :]
        return commands


def _bool(ok: bool) -> str:
    return "1" if ok else "0"


class Lx200Session:
    """State of one client connection: target, precision and manual slew rate."""

    def __init__(self, mount: MountService) -> None:
        self._mount = mount
        self._high_precision = True
        self._target_ra: float | None = None
        self._target_dec: float | None = None
        self._slew_rate = 64 * SIDEREAL_DEG_S
        self._handlers: dict[str, Callable[[str], str | None]] = {
            "GR": self._get_ra,
            "GD": self._get_dec,
            "GA": self._get_altitude,
            "GZ": self._get_azimuth,
            "GS": self._get_sidereal_time,
            "Gt": self._get_latitude,
            "Gg": self._get_longitude,
            "GL": self._get_local_time,
            "GC": self._get_date,
            "GG": lambda _: "+00#",
            "Gm": self._get_pier_side,
            "GVP": lambda _: "SkyWander#",
            "GVF": lambda _: "SkyWander#",
            "GVN": lambda _: f"{__version__}#",
            "Sr": self._set_target_ra,
            "Sd": self._set_target_dec,
            "St": self._set_latitude,
            "Sg": self._set_longitude,
            "SL": lambda _: "1",
            "SC": lambda _: "1",
            "SG": lambda _: "1",
            "MS": self._slew,
            "CM": self._sync,
            "Mg": self._pulse_guide,
            "D": self._slewing_indicator,
            "U": self._toggle_precision,
            "RG": lambda _: self._set_rate(0.5 * SIDEREAL_DEG_S),
            "RC": lambda _: self._set_rate(8 * SIDEREAL_DEG_S),
            "RM": lambda _: self._set_rate(64 * SIDEREAL_DEG_S),
            "RS": lambda _: self._set_rate(self._mount.max_rate_deg_s),
            "hP": lambda _: self._attempt(self._mount.park),
            "hR": lambda _: self._attempt(self._mount.unpark),
            "hC": lambda _: self._attempt(self._mount.goto_home),
            "hF": lambda _: self._attempt(self._mount.reset_at_home),
            "A+": lambda _: self._attempt(self._mount.align_add_star),
            "AC": lambda _: self._attempt(self._mount.align_clear),
            "A": self._align_start,
            "Te": lambda _: self._attempt(lambda: self._mount.set_tracking(True)),
            "Td": lambda _: self._attempt(lambda: self._mount.set_tracking(False)),
        }

    def handle(self, command: str) -> str | None:
        """Reply to one command (`:XX...#` or the ACK byte); None means no reply."""
        if command == ACK:
            return "G"  # German equatorial mount
        body = command.strip(":#")
        try:
            return self._dispatch(body)
        except MountError as error:
            log.info("lx200 %s refused: %s", command, error)
            return "0"
        except ValueError:
            return "0"

    def _dispatch(self, body: str) -> str | None:
        if body == "Q":
            self._mount.abort()
            return None
        if len(body) == 2 and body[0] in "MQ" and body[1] in _DIRECTIONS:
            rate = self._slew_rate if body[0] == "M" else 0.0
            self._mount.move_direction(_DIRECTIONS[body[1]], rate)
            return None
        if body in _TRACKING_RATES:
            self._mount.set_tracking_rate(_TRACKING_RATES[body])
            return None
        for length in (3, 2, 1):
            handler = self._handlers.get(body[:length])
            if handler is not None:
                return handler(body[length:])
        return "0"

    # --------------------------------------------------------------- queries

    def _get_ra(self, _: str) -> str:
        jnow = self._mount.status().jnow
        return format_hms(degrees_to_hours(jnow.ra), self._high_precision) + "#"

    def _get_dec(self, _: str) -> str:
        return format_dms(self._mount.status().jnow.dec, self._high_precision) + "#"

    def _get_altitude(self, _: str) -> str:
        return format_dms(self._mount.status().observed.alt, self._high_precision) + "#"

    def _get_azimuth(self, _: str) -> str:
        return format_dms(self._mount.status().observed.az, self._high_precision)[1:] + "#"

    def _get_sidereal_time(self, _: str) -> str:
        return format_hms(degrees_to_hours(self._mount.status().sidereal_time), True) + "#"

    def _get_latitude(self, _: str) -> str:
        return format_dms(self._mount.site.latitude, high_precision=False) + "#"

    def _get_longitude(self, _: str) -> str:
        west = -self._mount.site.longitude
        sign = "-" if west < 0 else "+"
        degrees, minutes = divmod(round(abs(west) * 60), 60)
        return f"{sign}{degrees:03d}*{minutes:02d}#"

    def _get_local_time(self, _: str) -> str:
        return self._mount.status().utc.strftime("%H:%M:%S#")

    def _get_date(self, _: str) -> str:
        return self._mount.status().utc.strftime("%m/%d/%y#")

    def _get_pier_side(self, _: str) -> str:
        return "E#" if self._mount.status().pier_side is PierSide.EAST else "W#"

    def _slewing_indicator(self, _: str) -> str:
        return "\x7f#" if self._mount.status().slewing else "#"

    # --------------------------------------------------------------- settings

    def _toggle_precision(self, _: str) -> None:
        self._high_precision = not self._high_precision

    def _set_rate(self, rate: float) -> None:
        self._slew_rate = rate

    def _set_target_ra(self, argument: str) -> str:
        hours = parse_sexagesimal(argument)
        if not 0 <= hours < 24:
            return "0"
        self._target_ra = hours_to_degrees(hours)
        return "1"

    def _set_target_dec(self, argument: str) -> str:
        dec = parse_sexagesimal(argument)
        if not -90 <= dec <= 90:
            return "0"
        self._target_dec = dec
        return "1"

    def _replace_site(self, **changes: float) -> None:
        site = self._mount.site
        values = {
            "latitude": site.latitude,
            "longitude": site.longitude,
            "elevation": site.elevation,
            "pressure_hpa": site.pressure_hpa,
            "temperature_c": site.temperature_c,
            "relative_humidity": site.relative_humidity,
        }
        self._mount.set_site(Site(**{**values, **changes}))

    def _set_latitude(self, argument: str) -> str:
        latitude = parse_sexagesimal(argument)
        if not -90 <= latitude <= 90:
            return "0"
        self._replace_site(latitude=latitude)
        return "1"

    def _set_longitude(self, argument: str) -> str:
        west = parse_sexagesimal(argument)
        if not -360 <= west <= 360:
            return "0"
        east = -west if west <= 180 else 360 - west
        self._replace_site(longitude=east)
        return "1"

    # --------------------------------------------------------------- actions

    def _target(self) -> EquatorialCoordinate:
        if self._target_ra is None or self._target_dec is None:
            raise ValueError("target not set")
        return EquatorialCoordinate(self._target_ra, self._target_dec)

    def _slew(self, _: str) -> str:
        try:
            self._mount.goto_jnow(self._target())
        except OutsideLimits as error:
            return f"1{error}#"
        except (MountError, ValueError) as error:
            return f"2{error}#"
        return "0"

    def _sync(self, _: str) -> str:
        self._mount.sync_jnow(self._target())
        return "Coordinates matched#"

    def _pulse_guide(self, argument: str) -> None:
        direction = _DIRECTIONS[argument[0]]
        self._mount.pulse_guide(direction, int(argument[1:]))

    def _align_start(self, argument: str) -> str:
        if len(argument) != 1 or argument not in "23456789":
            return "0"
        return self._attempt(lambda: self._mount.align_start(int(argument)))

    def _attempt(self, action: Callable[[], None]) -> str:
        try:
            action()
        except MountError as error:
            log.info("lx200 action refused: %s", error)
            return "0"
        return "1"
