import asyncio

import pytest
from helpers.fake_mount import FakeMount

from skywander.adapters.lx200 import create
from skywander.adapters.lx200.commands import CommandSplitter, Lx200Session
from skywander.application.status import GuideDirection
from skywander.domain.coordinates import EquatorialCoordinate
from skywander.domain.errors import OutsideLimits, Parked
from skywander.domain.pier import PierSide


def session(mount: FakeMount | None = None) -> tuple[Lx200Session, FakeMount]:
    mount = mount or FakeMount()
    return Lx200Session(mount.as_service()), mount


def test_get_ra_and_dec_in_high_precision() -> None:
    lx, _ = session()
    assert lx.handle(":GR#") == "12:31:12#"
    assert lx.handle(":GD#") == "-30*36:00#"


def test_precision_toggle_switches_to_low_precision() -> None:
    lx, _ = session()
    assert lx.handle(":U#") is None
    assert lx.handle(":GR#") == "12:31.2#"
    assert lx.handle(":GD#") == "-30*36#"


def test_set_target_and_slew_uses_jnow() -> None:
    lx, mount = session()
    assert lx.handle(":Sr12:30:00#") == "1"
    assert lx.handle(":Sd-20*30:00#") == "1"
    assert lx.handle(":MS#") == "0"
    name, (target,) = mount.calls[-1]
    assert name == "goto_jnow"
    assert target == EquatorialCoordinate(pytest.approx(187.5), pytest.approx(-20.5))


def test_low_precision_target_is_accepted() -> None:
    lx, mount = session()
    assert lx.handle(":Sr12:30.5#") == "1"
    assert lx.handle(":Sd+45*30#") == "1"
    lx.handle(":MS#")
    target = mount.calls[-1][1][0]
    assert target.ra == pytest.approx(187.625)
    assert target.dec == pytest.approx(45.5)


def test_slew_below_horizon_reports_error_one() -> None:
    lx, _ = session(FakeMount(fail_with=OutsideLimits("below horizon limit")))
    lx.handle(":Sr12:30:00#")
    lx.handle(":Sd+80*00:00#")
    assert lx.handle(":MS#") == "1below horizon limit#"


def test_slew_while_parked_reports_error_two() -> None:
    lx, _ = session(FakeMount(fail_with=Parked()))
    lx.handle(":Sr12:30:00#")
    lx.handle(":Sd+10*00:00#")
    assert lx.handle(":MS#") == "2mount is parked#"


def test_slew_without_target_is_refused() -> None:
    lx, mount = session()
    assert lx.handle(":MS#") == "2target not set#"
    assert mount.calls == []


def test_sync_replies_coordinates_matched() -> None:
    lx, mount = session()
    lx.handle(":Sr01:00:00#")
    lx.handle(":Sd+10*00:00#")
    assert lx.handle(":CM#") == "Coordinates matched#"
    assert mount.names()[-1] == "sync_jnow"


def test_manual_motion_and_stop() -> None:
    lx, mount = session()
    lx.handle(":RM#")
    assert lx.handle(":Mn#") is None
    expected_rate = pytest.approx(64 * 15.041067 / 3600)
    assert mount.calls[-1] == ("move_direction", (GuideDirection.NORTH, expected_rate))
    assert lx.handle(":Qn#") is None
    assert mount.calls[-1] == ("move_direction", (GuideDirection.NORTH, 0.0))
    assert lx.handle(":Q#") is None
    assert mount.names()[-1] == "abort"


def test_pulse_guide_command() -> None:
    lx, mount = session()
    assert lx.handle(":Mgw1000#") is None
    assert mount.calls[-1] == ("pulse_guide", (GuideDirection.WEST, 1000))


def test_invalid_declination_is_rejected() -> None:
    lx, mount = session()
    assert lx.handle(":Sdxx#") == "0"
    assert lx.handle(":Sd+95*00:00#") == "0"
    assert mount.calls == []


def test_unknown_command_replies_zero() -> None:
    lx, _ = session()
    assert lx.handle(":XYZ#") == "0"


def test_slewing_indicator_and_pier_side() -> None:
    lx, mount = session()
    assert lx.handle(":D#") == "#"
    mount.update(slewing=True)
    assert lx.handle(":D#") == "\x7f#"
    assert lx.handle(":Gm#") == "W#"
    mount.update(pier_side=PierSide.EAST)
    assert lx.handle(":Gm#") == "E#"


def test_park_unpark_home_and_tracking() -> None:
    lx, mount = session()
    assert lx.handle(":hP#") == "1"
    assert lx.handle(":hR#") == "1"
    assert lx.handle(":hC#") == "1"
    assert lx.handle(":hF#") == "1"
    assert lx.handle(":Td#") == "1"
    assert mount.names() == ["park", "unpark", "goto_home", "reset_at_home", "set_tracking"]


def test_site_queries_use_lx200_west_positive_longitude() -> None:
    lx, _ = session()
    assert lx.handle(":Gt#") == "-20*20#"
    assert lx.handle(":Gg#") == "+040*20#"


def test_set_latitude_updates_site() -> None:
    lx, mount = session()
    assert lx.handle(":St-22*30#") == "1"
    assert mount.site.latitude == pytest.approx(-22.5)


def test_splitter_handles_ack_partial_and_merged_commands() -> None:
    splitter = CommandSplitter()
    assert splitter.feed(b"\x06:GR") == ["\x06"]
    assert splitter.feed(b"#:GD#junk:Q#") == [":GR#", ":GD#", ":Q#"]


async def test_tcp_server_answers_commands() -> None:
    mount = FakeMount()
    frontend = create({"host": "127.0.0.1", "port": 0})
    await frontend.start(mount.as_service())
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", frontend.port)
        writer.write(b"\x06:GR#:Q#:GD#")
        await writer.drain()
        reply = await asyncio.wait_for(reader.readuntil(b"#"), 1)
        assert reply == b"G12:31:12#"
        assert await asyncio.wait_for(reader.readuntil(b"#"), 1) == b"-30*36:00#"
        writer.close()
    finally:
        await frontend.stop()
