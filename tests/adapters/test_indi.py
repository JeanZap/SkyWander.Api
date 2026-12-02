import asyncio
import xml.etree.ElementTree as ET

import pytest
from helpers.fake_mount import FakeMount

from skywander.adapters.indi import create
from skywander.adapters.indi.device import IndiMountDevice
from skywander.adapters.indi.stream import XmlStreamParser
from skywander.application.status import GuideDirection, MountState
from skywander.domain.errors import OutsideLimits

DEVICE = "SkyWander Mount"


def device(mount: FakeMount | None = None) -> tuple[IndiMountDevice, FakeMount]:
    mount = mount or FakeMount()
    return IndiMountDevice(mount.as_service()), mount


def send(dev: IndiMountDevice, xml: str) -> list[ET.Element]:
    return [ET.fromstring(reply) for reply in dev.handle(ET.fromstring(xml))]


def new_switch(name: str, **elements: str) -> str:
    ones = "".join(f'<oneSwitch name="{k}">{v}</oneSwitch>' for k, v in elements.items())
    return f'<newSwitchVector device="{DEVICE}" name="{name}">{ones}</newSwitchVector>'


def new_number(name: str, **elements: float) -> str:
    ones = "".join(f'<oneNumber name="{k}">{v}</oneNumber>' for k, v in elements.items())
    return f'<newNumberVector device="{DEVICE}" name="{name}">{ones}</newNumberVector>'


def test_get_properties_defines_standard_telescope_properties() -> None:
    dev, _ = device()
    replies = send(dev, '<getProperties version="1.7"/>')
    names = {(r.tag, r.get("name")) for r in replies}
    assert ("defNumberVector", "EQUATORIAL_EOD_COORD") in names
    assert ("defSwitchVector", "ON_COORD_SET") in names
    assert ("defSwitchVector", "TELESCOPE_PARK") in names
    assert ("defNumberVector", "TELESCOPE_TIMED_GUIDE_WE") in names
    info = next(r for r in replies if r.get("name") == "DRIVER_INFO")
    interface = next(e for e in info if e.get("name") == "DRIVER_INTERFACE")
    assert interface.text and interface.text.strip() == "5"
    assert all(r.get("device") == DEVICE for r in replies)


def test_get_properties_for_another_device_is_ignored() -> None:
    dev, _ = device()
    assert send(dev, '<getProperties version="1.7" device="Other"/>') == []


def test_coordinates_report_jnow_in_hours() -> None:
    dev, _ = device()
    coord = next(r for r in dev.poll(force=True) if r.startswith("<setNumberVector")
                 and 'EQUATORIAL_EOD_COORD' in r)
    values = {e.get("name"): float(e.text or 0) for e in ET.fromstring(coord)}
    assert values["RA"] == pytest.approx(187.8 / 15)
    assert values["DEC"] == pytest.approx(-30.6)


def test_sync_mode_then_coordinates_calls_sync() -> None:
    dev, mount = device()
    send(dev, new_switch("ON_COORD_SET", SYNC="On"))
    send(dev, new_number("EQUATORIAL_EOD_COORD", RA=12.5, DEC=-20.0))
    name, (target,) = mount.calls[-1]
    assert name == "sync_jnow"
    assert target.ra == pytest.approx(187.5)


def test_slew_mode_calls_goto() -> None:
    dev, mount = device()
    send(dev, new_switch("ON_COORD_SET", SLEW="On"))
    replies = send(dev, new_number("EQUATORIAL_EOD_COORD", RA=1.0, DEC=10.0))
    assert mount.names()[-1] == "goto_jnow"
    assert replies[-1].get("state") == "Busy"


def test_rejected_goto_reports_alert_with_message() -> None:
    dev, _ = device(FakeMount(fail_with=OutsideLimits("below horizon limit")))
    replies = send(dev, new_number("EQUATORIAL_EOD_COORD", RA=1.0, DEC=80.0))
    assert replies[-1].get("state") == "Alert"
    assert "below horizon" in (replies[-1].get("message") or "")


def test_abort_switch_calls_abort() -> None:
    dev, mount = device()
    send(dev, new_switch("TELESCOPE_ABORT_MOTION", ABORT="On"))
    assert mount.names() == ["abort"]


def test_timed_guide_calls_pulse_guide() -> None:
    dev, mount = device()
    send(dev, new_number("TELESCOPE_TIMED_GUIDE_WE", TIMED_GUIDE_W=500, TIMED_GUIDE_E=0))
    assert mount.calls == [("pulse_guide", (GuideDirection.WEST, 500))]


def test_motion_switches_start_and_stop() -> None:
    dev, mount = device()
    send(dev, new_switch("TELESCOPE_MOTION_NS", MOTION_NORTH="On", MOTION_SOUTH="Off"))
    send(dev, new_switch("TELESCOPE_MOTION_NS", MOTION_NORTH="Off", MOTION_SOUTH="Off"))
    assert [c[1][1] > 0 for c in mount.calls] == [True, False]


def test_park_and_tracking_switches() -> None:
    dev, mount = device()
    send(dev, new_switch("TELESCOPE_PARK", PARK="On", UNPARK="Off"))
    send(dev, new_switch("TELESCOPE_TRACK_STATE", TRACK_ON="Off", TRACK_OFF="On"))
    assert mount.calls == [("park", ()), ("set_tracking", (False,))]


def test_poll_reports_changes_only_when_state_changes() -> None:
    dev, mount = device()
    dev.poll(force=True)
    assert not any("TELESCOPE_PARK" in r for r in dev.poll())
    mount.update(state=MountState.PARKED, at_park=True)
    assert any("TELESCOPE_PARK" in r for r in dev.poll())


def test_stream_parser_handles_split_elements() -> None:
    parser = XmlStreamParser()
    first = parser.feed('<getProperties version="1.7"/><newSwitchVector dev')
    assert [e.tag for e in first] == ["getProperties"]
    tail = 'ice="X" name="Y"><oneSwitch name="A">On</oneSwitch></newSwitchVector>'
    assert [e.tag for e in parser.feed(tail)] == ["newSwitchVector"]


def test_stream_parser_recovers_from_garbage() -> None:
    parser = XmlStreamParser()
    parser.feed("<<<oops")
    assert [e.tag for e in parser.feed('<getProperties version="1.7"/>')] == ["getProperties"]


async def test_tcp_server_defines_properties_for_client() -> None:
    mount = FakeMount()
    frontend = create({"host": "127.0.0.1", "port": 0})
    await frontend.start(mount.as_service())
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", frontend.port)
        writer.write(b'<getProperties version="1.7"/>')
        await writer.drain()
        data = await asyncio.wait_for(reader.readuntil(b"</defNumberVector>"), 1)
        assert b"defNumberVector" in data
        writer.close()
    finally:
        await frontend.stop()
