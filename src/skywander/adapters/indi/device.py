"""The mount as an INDI telescope device (standard property names, JNow coordinates)."""

import logging
import xml.etree.ElementTree as ET
from collections.abc import Callable

from skywander import __version__
from skywander.adapters.indi.properties import (
    NumberElement,
    NumberVector,
    SwitchElement,
    SwitchVector,
    TextElement,
    TextVector,
    Vector,
)
from skywander.application.service import MountService
from skywander.application.status import (
    SIDEREAL_ARCSEC_PER_SECOND,
    GuideDirection,
    MountState,
    MountStatus,
    TrackingRate,
)
from skywander.astro.site import Site
from skywander.domain.coordinates import EquatorialCoordinate
from skywander.domain.errors import MountError
from skywander.domain.pier import PierSide

log = logging.getLogger(__name__)

TELESCOPE_INTERFACE = 1
GUIDER_INTERFACE = 4
MAIN = "Main Control"
MOTION = "Motion Control"
SITE = "Site Management"
ALIGNMENT = "Alignment"
ALIGN_MIN_STARS = 2
ALIGN_MAX_STARS = 9
SIDEREAL_DEG_S = SIDEREAL_ARCSEC_PER_SECOND / 3600.0
SLEW_RATES = {
    "SLEW_GUIDE": ("Guide", 0.5 * SIDEREAL_DEG_S),
    "SLEW_CENTERING": ("Centering", 8 * SIDEREAL_DEG_S),
    "SLEW_FIND": ("Find", 64 * SIDEREAL_DEG_S),
    "SLEW_MAX": ("Max", 0.0),  # replaced by the mount's maximum rate
}
TRACK_MODES = {
    "TRACK_SIDEREAL": TrackingRate.SIDEREAL,
    "TRACK_SOLAR": TrackingRate.SOLAR,
    "TRACK_LUNAR": TrackingRate.LUNAR,
}
GUIDE_ELEMENTS = {
    "TIMED_GUIDE_N": GuideDirection.NORTH,
    "TIMED_GUIDE_S": GuideDirection.SOUTH,
    "TIMED_GUIDE_W": GuideDirection.WEST,
    "TIMED_GUIDE_E": GuideDirection.EAST,
}
MOTION_ELEMENTS = {
    "MOTION_NORTH": GuideDirection.NORTH,
    "MOTION_SOUTH": GuideDirection.SOUTH,
    "MOTION_WEST": GuideDirection.WEST,
    "MOTION_EAST": GuideDirection.EAST,
}


def _switches(**labels: str) -> dict[str, SwitchElement]:
    return {name: SwitchElement(label) for name, label in labels.items()}


class IndiMountDevice:
    def __init__(self, mount: MountService, name: str = "SkyWander Mount") -> None:
        self._mount = mount
        self.name = name
        self._properties: dict[str, Vector] = {}
        self._last_reported: dict[str, str] = {}
        self._define_properties()
        self._handlers: dict[str, Callable[[Vector, dict[str, str]], str | None]] = {
            "CONNECTION": self._on_connection,
            "ON_COORD_SET": self._on_select,
            "EQUATORIAL_EOD_COORD": self._on_coordinates,
            "TELESCOPE_ABORT_MOTION": self._on_abort,
            "TELESCOPE_PARK": self._on_park,
            "TELESCOPE_TRACK_STATE": self._on_track_state,
            "TELESCOPE_TRACK_MODE": self._on_track_mode,
            "TELESCOPE_SLEW_RATE": self._on_select,
            "TELESCOPE_MOTION_NS": self._on_motion,
            "TELESCOPE_MOTION_WE": self._on_motion,
            "TELESCOPE_TIMED_GUIDE_NS": self._on_timed_guide,
            "TELESCOPE_TIMED_GUIDE_WE": self._on_timed_guide,
            "TELESCOPE_HOME": self._on_home,
            "GEOGRAPHIC_COORD": self._on_geographic,
            "ALIGN_STARS": self._on_align_stars,
            "ALIGN_ACTION": self._on_align_action,
        }

    # ------------------------------------------------------------------ definitions

    def _add(self, vector: Vector) -> None:
        self._properties[vector.name] = vector

    def _define_properties(self) -> None:
        d = self.name
        connection = SwitchVector(d, "CONNECTION", "Connection", MAIN,
                                  elements=_switches(CONNECT="Connect", DISCONNECT="Disconnect"))
        connection.select("CONNECT")
        self._add(connection)
        self._add(TextVector(d, "DRIVER_INFO", "Driver Info", "General Info", perm="ro",
                             elements={
                                 "DRIVER_NAME": TextElement("Name", "SkyWander"),
                                 "DRIVER_EXEC": TextElement("Exec", "skywander"),
                                 "DRIVER_VERSION": TextElement("Version", __version__),
                                 "DRIVER_INTERFACE": TextElement(
                                     "Interface", str(TELESCOPE_INTERFACE | GUIDER_INTERFACE)),
                             }))
        self._add(NumberVector(d, "EQUATORIAL_EOD_COORD", "Eq. Coordinates", MAIN, elements={
            "RA": NumberElement("RA (hh:mm:ss)", maximum=24, format="%010.6m"),
            "DEC": NumberElement("DEC (dd:mm:ss)", minimum=-90, maximum=90, format="%010.6m"),
        }))
        coord_set = SwitchVector(d, "ON_COORD_SET", "On Set", MAIN,
                                 elements=_switches(TRACK="Track", SLEW="Slew", SYNC="Sync"))
        coord_set.select("TRACK")
        self._add(coord_set)
        self._add(SwitchVector(d, "TELESCOPE_ABORT_MOTION", "Abort Motion", MAIN,
                               rule="AtMostOne", elements=_switches(ABORT="Abort")))
        self._add(SwitchVector(d, "TELESCOPE_PARK", "Parking", MAIN,
                               elements=_switches(PARK="Park(ed)", UNPARK="UnPark(ed)")))
        self._add(SwitchVector(d, "TELESCOPE_TRACK_STATE", "Tracking", MAIN,
                               elements=_switches(TRACK_ON="On", TRACK_OFF="Off")))
        track_mode = SwitchVector(d, "TELESCOPE_TRACK_MODE", "Track Mode", MAIN,
                                  elements=_switches(TRACK_SIDEREAL="Sidereal",
                                                     TRACK_SOLAR="Solar", TRACK_LUNAR="Lunar"))
        track_mode.select("TRACK_SIDEREAL")
        self._add(track_mode)
        self._add(SwitchVector(d, "TELESCOPE_PIER_SIDE", "Pier Side", MAIN, perm="ro",
                               elements=_switches(PIER_WEST="West (pointing east)",
                                                  PIER_EAST="East (pointing west)")))
        self._add(SwitchVector(d, "TELESCOPE_HOME", "Home", MAIN, rule="AtMostOne",
                               elements=_switches(SET="Reset at home", GO="Go home")))
        slew_rate = SwitchVector(d, "TELESCOPE_SLEW_RATE", "Slew Rate", MOTION, elements={
            name: SwitchElement(label) for name, (label, _) in SLEW_RATES.items()})
        slew_rate.select("SLEW_FIND")
        self._add(slew_rate)
        self._add(SwitchVector(d, "TELESCOPE_MOTION_NS", "Motion N/S", MOTION, rule="AtMostOne",
                               elements=_switches(MOTION_NORTH="North", MOTION_SOUTH="South")))
        self._add(SwitchVector(d, "TELESCOPE_MOTION_WE", "Motion W/E", MOTION, rule="AtMostOne",
                               elements=_switches(MOTION_WEST="West", MOTION_EAST="East")))
        self._add(NumberVector(d, "TELESCOPE_TIMED_GUIDE_NS", "Guide N/S", MOTION, elements={
            "TIMED_GUIDE_N": NumberElement("North (ms)", maximum=60000, step=100),
            "TIMED_GUIDE_S": NumberElement("South (ms)", maximum=60000, step=100),
        }))
        self._add(NumberVector(d, "TELESCOPE_TIMED_GUIDE_WE", "Guide W/E", MOTION, elements={
            "TIMED_GUIDE_W": NumberElement("West (ms)", maximum=60000, step=100),
            "TIMED_GUIDE_E": NumberElement("East (ms)", maximum=60000, step=100),
        }))
        site = self._mount.site
        self._add(NumberVector(d, "GEOGRAPHIC_COORD", "Location", SITE, elements={
            "LAT": NumberElement("Lat (dd:mm:ss)", site.latitude, -90, 90, format="%010.6m"),
            "LONG": NumberElement("Lon (dd:mm:ss)", site.longitude % 360, 0, 360,
                                  format="%010.6m"),
            "ELEV": NumberElement("Elevation (m)", site.elevation, -200, 10000),
        }))
        self._add(NumberVector(d, "ALIGN_STARS", "Alignment stars", ALIGNMENT, elements={
            "STARS": NumberElement("Stars", 3, ALIGN_MIN_STARS, ALIGN_MAX_STARS, 1, "%.0f"),
        }))
        self._add(SwitchVector(d, "ALIGN_ACTION", "Alignment", ALIGNMENT, rule="AtMostOne",
                               elements=_switches(START="Start", ADD="Add star", CLEAR="Clear")))
        self._add(TextVector(d, "ALIGN_STATUS", "Alignment status", ALIGNMENT, perm="ro",
                             elements={"STATE": TextElement("State", "idle"),
                                       "RMS": TextElement("RMS", "-")}))
        self._add(TextVector(d, "TIME_UTC", "UTC", SITE, perm="ro", elements={
            "UTC": TextElement("UTC Time"), "OFFSET": TextElement("UTC Offset", "0"),
        }))

    # ------------------------------------------------------------------ inbound

    def handle(self, element: ET.Element) -> list[str]:
        """React to one client element; returns XML to broadcast."""
        target_device = element.get("device")
        if target_device not in (None, self.name):
            return []
        if element.tag == "getProperties":
            name = element.get("name")
            self._refresh(self._mount.status())
            return [v.define() for v in self._properties.values() if name in (None, v.name)]
        if not element.tag.startswith("new"):
            return []
        vector = self._properties.get(element.get("name", ""))
        handler = self._handlers.get(element.get("name", ""))
        if vector is None or handler is None:
            return []
        values = {child.get("name", ""): (child.text or "").strip() for child in element}
        try:
            message = handler(vector, values)
            vector.state = "Busy" if vector.state == "Busy" else "Ok"
        except (MountError, ValueError) as error:
            vector.state = "Alert"
            message = str(error)
        return [vector.set(message)]

    def _switch(self, name: str) -> SwitchVector:
        vector = self._properties[name]
        assert isinstance(vector, SwitchVector)
        return vector

    def _number(self, name: str) -> NumberVector:
        vector = self._properties[name]
        assert isinstance(vector, NumberVector)
        return vector

    @staticmethod
    def _turned_on(values: dict[str, str]) -> str | None:
        return next((name for name, value in values.items() if value == "On"), None)

    def _on_connection(self, vector: Vector, values: dict[str, str]) -> None:
        del values
        assert isinstance(vector, SwitchVector)
        vector.select("CONNECT")  # the mount is always connected to its own controller

    def _on_select(self, vector: Vector, values: dict[str, str]) -> None:
        assert isinstance(vector, SwitchVector)
        chosen = self._turned_on(values)
        if chosen not in vector.elements:
            raise ValueError("no valid switch turned on")
        vector.select(chosen)

    def _on_coordinates(self, vector: Vector, values: dict[str, str]) -> str | None:
        assert isinstance(vector, NumberVector)
        target = EquatorialCoordinate(float(values["RA"]) * 15.0, float(values["DEC"]))
        if self._switch("ON_COORD_SET").selected == "SYNC":
            self._mount.sync_jnow(target)
            vector.state = "Ok"
            return None
        self._mount.goto_jnow(target)
        vector.state = "Busy"
        return None

    def _on_abort(self, vector: Vector, values: dict[str, str]) -> None:
        assert isinstance(vector, SwitchVector)
        if self._turned_on(values):
            self._mount.abort()
        vector.select(None)

    def _on_park(self, vector: Vector, values: dict[str, str]) -> None:
        del vector
        chosen = self._turned_on(values)
        if chosen == "PARK":
            self._mount.park()
        elif chosen == "UNPARK":
            self._mount.unpark()

    def _on_track_state(self, vector: Vector, values: dict[str, str]) -> None:
        assert isinstance(vector, SwitchVector)
        chosen = self._turned_on(values)
        self._mount.set_tracking(chosen == "TRACK_ON")
        vector.select(chosen)

    def _on_track_mode(self, vector: Vector, values: dict[str, str]) -> None:
        self._on_select(vector, values)
        assert isinstance(vector, SwitchVector) and vector.selected is not None
        self._mount.set_tracking_rate(TRACK_MODES[vector.selected])

    def _slew_rate(self) -> float:
        selected = self._switch("TELESCOPE_SLEW_RATE").selected or "SLEW_FIND"
        rate = SLEW_RATES[selected][1]
        return rate or self._mount.max_rate_deg_s

    def _on_motion(self, vector: Vector, values: dict[str, str]) -> None:
        assert isinstance(vector, SwitchVector)
        chosen = self._turned_on(values)
        if chosen is None:
            first = next(iter(vector.elements))
            self._mount.move_direction(MOTION_ELEMENTS[first], 0.0)
        else:
            self._mount.move_direction(MOTION_ELEMENTS[chosen], self._slew_rate())
        vector.select(chosen)

    def _on_timed_guide(self, vector: Vector, values: dict[str, str]) -> None:
        assert isinstance(vector, NumberVector)
        for name, value in values.items():
            duration = int(float(value))
            if name in GUIDE_ELEMENTS and duration > 0:
                self._mount.pulse_guide(GUIDE_ELEMENTS[name], duration)

    def _on_home(self, vector: Vector, values: dict[str, str]) -> None:
        assert isinstance(vector, SwitchVector)
        chosen = self._turned_on(values)
        if chosen == "SET":
            self._mount.reset_at_home()
        elif chosen == "GO":
            self._mount.goto_home()
        vector.select(None)

    def _on_geographic(self, vector: Vector, values: dict[str, str]) -> None:
        assert isinstance(vector, NumberVector)
        site = self._mount.site
        latitude = float(values.get("LAT", site.latitude))
        longitude = float(values.get("LONG", site.longitude % 360))
        elevation = float(values.get("ELEV", site.elevation))
        if longitude > 180:
            longitude -= 360
        self._mount.set_site(Site(latitude, longitude, elevation, site.pressure_hpa,
                                  site.temperature_c, site.relative_humidity))
        vector.elements["LAT"].value = latitude
        vector.elements["LONG"].value = longitude % 360
        vector.elements["ELEV"].value = elevation

    def _on_align_stars(self, vector: Vector, values: dict[str, str]) -> None:
        assert isinstance(vector, NumberVector)
        count = float(values["STARS"])
        # range first: it also refuses nan and inf, which int() cannot convert
        if not ALIGN_MIN_STARS <= count <= ALIGN_MAX_STARS or count != int(count):
            raise ValueError(
                f"stars must be an integer from {ALIGN_MIN_STARS} to {ALIGN_MAX_STARS}")
        vector.elements["STARS"].value = count

    def _on_align_action(self, vector: Vector, values: dict[str, str]) -> None:
        assert isinstance(vector, SwitchVector)
        chosen = self._turned_on(values)
        vector.select(None)
        if chosen == "START":
            self._mount.align_start(int(self._number("ALIGN_STARS").elements["STARS"].value))
        elif chosen == "ADD":
            self._mount.align_add_star()
        elif chosen == "CLEAR":
            self._mount.align_clear()

    # ------------------------------------------------------------------ outbound

    def _refresh(self, status: MountStatus) -> None:
        coordinates = self._number("EQUATORIAL_EOD_COORD")
        coordinates.elements["RA"].value = status.jnow.ra / 15.0
        coordinates.elements["DEC"].value = status.jnow.dec
        if status.state in (MountState.SLEWING, MountState.PARKING):
            coordinates.state = "Busy"
        elif coordinates.state != "Alert":
            coordinates.state = "Ok" if status.tracking else "Idle"
        park = self._switch("TELESCOPE_PARK")
        park.select("PARK" if status.at_park else "UNPARK")
        park.state = "Busy" if status.state is MountState.PARKING else "Ok"
        self._switch("TELESCOPE_TRACK_STATE").select("TRACK_ON" if status.tracking else "TRACK_OFF")
        self._switch("TELESCOPE_PIER_SIDE").select(
            "PIER_EAST" if status.pier_side is PierSide.EAST else "PIER_WEST"
        )
        alignment = status.alignment
        align_status = self._properties["ALIGN_STATUS"]
        assert isinstance(align_status, TextVector)
        if alignment.active:
            state = f"{alignment.stars_recorded}/{alignment.stars_expected} stars"
        else:
            state = "model active" if alignment.model_active else "idle"
        align_status.elements["STATE"].value = state
        align_status.elements["RMS"].value = (
            "-" if alignment.rms_arcsec is None else f"{alignment.rms_arcsec:.1f} arcsec")
        align_status.state = "Busy" if alignment.active else "Ok"
        utc = self._properties["TIME_UTC"]
        assert isinstance(utc, TextVector)
        utc.elements["UTC"].value = status.utc.strftime("%Y-%m-%dT%H:%M:%S")

    def poll(self, force: bool = False) -> list[str]:
        """XML for properties whose state changed (coordinates always, as INDI drivers do)."""
        self._refresh(self._mount.status())
        updates: list[str] = []
        for name in ("EQUATORIAL_EOD_COORD", "TELESCOPE_PARK", "TELESCOPE_TRACK_STATE",
                     "TELESCOPE_PIER_SIDE", "ALIGN_STATUS"):
            vector = self._properties[name]
            signature = f"{vector.state}:{vector.elements!r}"
            changed = signature != self._last_reported.get(name)
            if force or changed or name == "EQUATORIAL_EOD_COORD":
                updates.append(vector.set())
                self._last_reported[name] = signature
        return updates
