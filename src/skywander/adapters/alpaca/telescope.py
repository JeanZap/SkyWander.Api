"""ASCOM ITelescopeV3 members mapped onto MountService. Coordinates are J2000 (ICRS)."""

from collections.abc import Callable, Mapping
from typing import Any

from skywander import __version__
from skywander.application.service import MountService
from skywander.application.status import AxisId, GuideDirection, TrackingRate
from skywander.astro.site import Site
from skywander.domain.coordinates import EquatorialCoordinate
from skywander.domain.errors import (
    Busy,
    InvalidRequest,
    MountError,
    NotTrusted,
    OutsideLimits,
    Parked,
)
from skywander.domain.pier import PierSide

NOT_IMPLEMENTED = 0x400
INVALID_VALUE = 0x401
VALUE_NOT_SET = 0x402
INVALID_WHILE_PARKED = 0x408
INVALID_OPERATION = 0x40B
ACTION_NOT_IMPLEMENTED = 0x40C
DRIVER_ERROR = 0x500

_TRACKING_RATES = [TrackingRate.SIDEREAL, TrackingRate.LUNAR, TrackingRate.SOLAR,
                   TrackingRate.KING]
_GUIDE_DIRECTIONS = [GuideDirection.NORTH, GuideDirection.SOUTH, GuideDirection.EAST,
                     GuideDirection.WEST]
ALIGN_ACTIONS = ["Align.Start", "Align.AddStar", "Align.Clear"]
_PIER_SIDE = {PierSide.EAST: 0, PierSide.WEST: 1}


class AlpacaError(Exception):
    def __init__(self, number: int, message: str) -> None:
        super().__init__(message)
        self.number = number
        self.message = message


class UnknownMember(Exception):
    pass


class MissingParameter(Exception):
    pass


def translate(error: MountError) -> AlpacaError:
    if isinstance(error, Parked):
        return AlpacaError(INVALID_WHILE_PARKED, str(error))
    if isinstance(error, NotTrusted | Busy):
        return AlpacaError(INVALID_OPERATION, str(error))
    if isinstance(error, OutsideLimits):
        return AlpacaError(INVALID_VALUE, str(error))
    return AlpacaError(DRIVER_ERROR, str(error))


class Parameters:
    """Case-insensitive access to Alpaca query/form parameters with typed parsing."""

    def __init__(self, raw: Mapping[str, str]) -> None:
        self._values = {key.lower(): value for key, value in raw.items()}

    def text(self, name: str) -> str:
        try:
            return self._values[name.lower()]
        except KeyError:
            raise MissingParameter(name) from None

    def number(self, name: str) -> float:
        try:
            return float(self.text(name))
        except ValueError:
            raise AlpacaError(INVALID_VALUE, f"{name} must be a number") from None

    def integer(self, name: str) -> int:
        try:
            return int(self.text(name))
        except ValueError:
            raise AlpacaError(INVALID_VALUE, f"{name} must be an integer") from None

    def boolean(self, name: str) -> bool:
        value = self.text(name).strip().lower()
        if value not in ("true", "false"):
            raise AlpacaError(INVALID_VALUE, f"{name} must be true or false")
        return value == "true"

    def choice(self, name: str, options: list[Any]) -> Any:
        index = self.integer(name)
        if not 0 <= index < len(options):
            raise AlpacaError(INVALID_VALUE, f"{name} out of range")
        return options[index]


def _not_implemented(_: Parameters) -> Any:
    raise AlpacaError(NOT_IMPLEMENTED, "not implemented")


class AlpacaTelescope:
    def __init__(self, mount: MountService) -> None:
        self._mount = mount
        self._target_ra: float | None = None  # hours
        self._target_dec: float | None = None
        status = mount.status
        constant: Callable[[Any], Callable[[Parameters], Any]] = lambda v: lambda _: v  # noqa: E731
        self._getters: dict[str, Callable[[Parameters], Any]] = {
            "connected": constant(True),
            "connecting": constant(False),
            "name": constant("SkyWander"),
            "description": constant("SkyWander German equatorial mount"),
            "driverinfo": constant("SkyWander mount controller"),
            "driverversion": constant(__version__),
            "interfaceversion": constant(3),
            "supportedactions": constant(list(ALIGN_ACTIONS)),
            "alignmentmode": constant(2),
            "equatorialsystem": constant(2),
            "doesrefraction": constant(True),
            "rightascension": lambda _: status().icrs.ra / 15.0,
            "declination": lambda _: status().icrs.dec,
            "altitude": lambda _: status().observed.alt,
            "azimuth": lambda _: status().observed.az,
            "siderealtime": lambda _: status().sidereal_time / 15.0,
            "athome": lambda _: status().at_home,
            "atpark": lambda _: status().at_park,
            "slewing": lambda _: status().slewing,
            "tracking": lambda _: status().tracking,
            "ispulseguiding": lambda _: status().pulse_guiding,
            "sideofpier": lambda _: _PIER_SIDE[status().pier_side],
            "trackingrate": lambda _: _TRACKING_RATES.index(status().tracking_rate),
            "trackingrates": constant(list(range(len(_TRACKING_RATES)))),
            "utcdate": lambda _: status().utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "sitelatitude": lambda _: mount.site.latitude,
            "sitelongitude": lambda _: mount.site.longitude,
            "siteelevation": lambda _: mount.site.elevation,
            "guideratedeclination": lambda _: mount.guide_rate_deg_s,
            "guideraterightascension": lambda _: mount.guide_rate_deg_s,
            "declinationrate": constant(0.0),
            "rightascensionrate": constant(0.0),
            "slewsettletime": constant(0),
            "targetrightascension": lambda _: self._require(self._target_ra),
            "targetdeclination": lambda _: self._require(self._target_dec),
            "canfindhome": constant(True),
            "canpark": constant(True),
            "canpulseguide": constant(True),
            "cansetdeclinationrate": constant(False),
            "cansetguiderates": constant(False),
            "cansetpark": constant(True),
            "cansetpierside": constant(False),
            "cansetrightascensionrate": constant(False),
            "cansettracking": constant(True),
            "canslew": constant(False),
            "canslewaltaz": constant(False),
            "canslewaltazasync": constant(False),
            "canslewasync": constant(True),
            "cansync": constant(True),
            "cansyncaltaz": constant(False),
            "canunpark": constant(True),
            "canmoveaxis": lambda p: p.integer("Axis") in (0, 1),
            "axisrates": self._axis_rates,
            "destinationsideofpier": self._destination_side,
            "aperturearea": _not_implemented,
            "aperturediameter": _not_implemented,
            "focallength": _not_implemented,
        }
        self._setters: dict[str, Callable[[Parameters], Any]] = {
            "action": self._action,
            "connected": lambda p: self._validate_connected(p),
            "tracking": lambda p: mount.set_tracking(p.boolean("Tracking")),
            "trackingrate": lambda p: mount.set_tracking_rate(
                p.choice("TrackingRate", _TRACKING_RATES)),
            "targetrightascension": self._set_target_ra,
            "targetdeclination": self._set_target_dec,
            "sitelatitude": lambda p: self._replace_site(latitude=p.number("SiteLatitude")),
            "sitelongitude": lambda p: self._replace_site(longitude=p.number("SiteLongitude")),
            "siteelevation": lambda p: self._replace_site(elevation=p.number("SiteElevation")),
            "slewtocoordinatesasync": lambda p: mount.goto(self._coordinates(p)),
            "slewtotargetasync": lambda _: mount.goto(self._target()),
            "synctocoordinates": lambda p: mount.sync(self._coordinates(p)),
            "synctotarget": lambda _: mount.sync(self._target()),
            "abortslew": lambda _: mount.abort(),
            "park": lambda _: mount.park(),
            "unpark": lambda _: mount.unpark(),
            "setpark": lambda _: mount.set_park(),
            "findhome": lambda _: mount.goto_home(),
            "moveaxis": lambda p: mount.move_axis(
                p.choice("Axis", [AxisId.PRIMARY, AxisId.SECONDARY]), p.number("Rate")),
            "pulseguide": lambda p: mount.pulse_guide(
                p.choice("Direction", _GUIDE_DIRECTIONS), p.integer("Duration")),
            "slewtocoordinates": _not_implemented,
            "slewtotarget": _not_implemented,
            "utcdate": _not_implemented,
            "sideofpier": _not_implemented,
        }

    # ------------------------------------------------------------------ dispatch

    def get(self, member: str, params: Parameters) -> Any:
        getter = self._getters.get(member)
        if getter is None:
            raise UnknownMember(member)
        return self._call(getter, params)

    def put(self, member: str, params: Parameters) -> Any:
        setter = self._setters.get(member)
        if setter is None:
            raise UnknownMember(member)
        return self._call(setter, params)

    @staticmethod
    def _call(function: Callable[[Parameters], Any], params: Parameters) -> Any:
        try:
            return function(params)
        except MountError as error:
            raise translate(error) from error

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _validate_connected(params: Parameters) -> None:
        """The mount is always connected to its own controller; only validate the value."""
        params.boolean("Connected")

    @staticmethod
    def _require(value: float | None) -> float:
        if value is None:
            raise AlpacaError(VALUE_NOT_SET, "target not set")
        return value

    @staticmethod
    def _coordinates(params: Parameters) -> EquatorialCoordinate:
        ra_hours = params.number("RightAscension")
        dec = params.number("Declination")
        if not 0 <= ra_hours < 24 or not -90 <= dec <= 90:
            raise AlpacaError(INVALID_VALUE, "coordinates out of range")
        return EquatorialCoordinate(ra_hours * 15.0, dec)

    def _target(self) -> EquatorialCoordinate:
        return EquatorialCoordinate(
            self._require(self._target_ra) * 15.0, self._require(self._target_dec)
        )

    def _set_target_ra(self, params: Parameters) -> None:
        value = params.number("TargetRightAscension")
        if not 0 <= value < 24:
            raise AlpacaError(INVALID_VALUE, "right ascension out of range")
        self._target_ra = value

    def _set_target_dec(self, params: Parameters) -> None:
        value = params.number("TargetDeclination")
        if not -90 <= value <= 90:
            raise AlpacaError(INVALID_VALUE, "declination out of range")
        self._target_dec = value

    def _action(self, params: Parameters) -> str:
        name = params.text("Action").lower()
        try:
            if name == "align.start":
                stars = params.integer("Parameters")
                if not 2 <= stars <= 9:
                    raise AlpacaError(INVALID_VALUE, "Parameters must be between 2 and 9 stars")
                self._mount.align_start(stars)
            elif name == "align.addstar":
                self._mount.align_add_star()
            elif name == "align.clear":
                self._mount.align_clear()
            else:
                raise AlpacaError(
                    ACTION_NOT_IMPLEMENTED, f"action {params.text('Action')} not implemented"
                )
        except InvalidRequest as error:
            # the alignment refusals (no session, failed fit) depend on the mount's state
            raise AlpacaError(INVALID_OPERATION, str(error)) from None
        return "ok"

    def _axis_rates(self, params: Parameters) -> list[dict[str, float]]:
        if params.integer("Axis") not in (0, 1):
            return []
        return [{"Minimum": 0.0, "Maximum": self._mount.max_rate_deg_s}]

    def _destination_side(self, params: Parameters) -> int:
        return _PIER_SIDE[self._mount.destination_side(self._coordinates(params))]

    def _replace_site(self, **changes: float) -> None:
        site = self._mount.site
        values = {
            "latitude": site.latitude, "longitude": site.longitude,
            "elevation": site.elevation, "pressure_hpa": site.pressure_hpa,
            "temperature_c": site.temperature_c, "relative_humidity": site.relative_humidity,
        }
        self._mount.set_site(Site(**{**values, **changes}))
