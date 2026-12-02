import asyncio
import struct

import pytest
from helpers.fake_mount import FakeMount

from skywander.adapters.stellarium import create
from skywander.adapters.stellarium.protocol import FrameReader, decode_goto, encode_position
from skywander.domain.coordinates import EquatorialCoordinate
from skywander.domain.errors import OutsideLimits

ARCSEC = 1 / 3600


def goto_frame(ra: float, dec: float) -> bytes:
    return struct.pack("<HHqIi", 20, 0, 0, round(ra / 360 * 2**32) % 2**32, round(dec / 90 * 2**30))


def test_goto_frame_decodes_to_degrees() -> None:
    coord = decode_goto(goto_frame(279.2347, 38.7837))
    assert coord.ra == pytest.approx(279.2347, abs=0.1 * ARCSEC)
    assert coord.dec == pytest.approx(38.7837, abs=0.1 * ARCSEC)


def test_position_frame_layout() -> None:
    frame = encode_position(EquatorialCoordinate(180.0, -45.0), time_us=123)
    length, kind, time_us, ra, dec, status = struct.unpack("<HHqIii", frame)
    assert (length, kind, time_us, status) == (24, 0, 123, 0)
    assert ra == 2**31
    assert dec == -(2**29)


def test_reader_reassembles_split_frames() -> None:
    reader = FrameReader()
    frame = goto_frame(10, 20)
    assert reader.feed(frame[:3]) == []
    assert reader.feed(frame[3:11]) == []
    assert reader.feed(frame[11:]) == [frame]


def test_reader_splits_merged_frames() -> None:
    reader = FrameReader()
    first, second = goto_frame(10, 20), goto_frame(30, 40)
    assert reader.feed(first + second) == [first, second]


def test_reader_drops_garbage_and_recovers() -> None:
    reader = FrameReader()
    assert reader.feed(b"\x01\x00\xff") == []
    assert reader.feed(goto_frame(1, 2)) == [goto_frame(1, 2)]


async def start_frontend(mount: FakeMount) -> tuple[object, int]:
    frontend = create({"host": "127.0.0.1", "port": 0, "report_interval": 0.05})
    await frontend.start(mount.as_service())
    return frontend, frontend.port  # type: ignore[attr-defined]


async def test_client_goto_reaches_mount_and_position_is_reported() -> None:
    mount = FakeMount()
    frontend, port = await start_frontend(mount)
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(goto_frame(100.0, -20.0))
        await writer.drain()
        report = await asyncio.wait_for(reader.readexactly(24), 1)
        _, _, _, ra, dec, _ = struct.unpack("<HHqIii", report)
        assert ra / 2**32 * 360 == pytest.approx(187.5, abs=ARCSEC)
        assert dec / 2**30 * 90 == pytest.approx(-30.5, abs=ARCSEC)
        for _ in range(20):
            if mount.calls:
                break
            await asyncio.sleep(0.01)
        assert mount.names() == ["goto"]
        target = mount.calls[0][1][0]
        assert target.ra == pytest.approx(100.0, abs=ARCSEC)
        writer.close()
    finally:
        await frontend.stop()  # type: ignore[attr-defined]


async def test_rejected_goto_keeps_connection_open() -> None:
    mount = FakeMount(fail_with=OutsideLimits("below horizon limit"))
    frontend, port = await start_frontend(mount)
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(goto_frame(100.0, 80.0))
        await writer.drain()
        await asyncio.sleep(0.1)
        assert await asyncio.wait_for(reader.readexactly(24), 1)
        writer.close()
    finally:
        await frontend.stop()  # type: ignore[attr-defined]
