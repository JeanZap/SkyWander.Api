"""Stellarium "telescope control" binary protocol (client = Stellarium, J2000 coordinates).

Goto (client -> server):            <HHqIi : length=20, type=0, time_us, ra, dec
Current position (server -> client): <HHqIii: length=24, type=0, time_us, ra, dec, status
RA: unsigned 32-bit, 0x100000000 = 24h. Dec: signed 32-bit, 0x40000000 = 90 degrees.
"""

import struct

from skywander.domain.angles import normalize_360
from skywander.domain.coordinates import EquatorialCoordinate

_GOTO = struct.Struct("<HHqIi")
_POSITION = struct.Struct("<HHqIii")
_MIN_FRAME = 4
_MAX_FRAME = 1024
MESSAGE_GOTO = 0
GOTO_FRAME_SIZE = _GOTO.size


def frame_type(frame: bytes) -> int:
    return int(struct.unpack_from("<H", frame, 2)[0])


def decode_goto(frame: bytes) -> EquatorialCoordinate:
    _, _, _, ra, dec = _GOTO.unpack_from(frame)
    return EquatorialCoordinate(ra=ra * 360.0 / 2**32, dec=dec * 90.0 / 2**30)


def encode_position(coord: EquatorialCoordinate, time_us: int, status: int = 0) -> bytes:
    ra = round(normalize_360(coord.ra) / 360.0 * 2**32) % 2**32
    dec = round(coord.dec / 90.0 * 2**30)
    return _POSITION.pack(_POSITION.size, 0, time_us, ra, dec, status)


class FrameReader:
    """Splits a TCP byte stream into frames using each frame's leading length field."""

    def __init__(self) -> None:
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        self._buffer.extend(data)
        frames: list[bytes] = []
        while len(self._buffer) >= 2:
            length = int(struct.unpack_from("<H", self._buffer)[0])
            if not _MIN_FRAME <= length <= _MAX_FRAME:
                self._buffer.clear()  # lost sync: drop what we have and wait for a new frame
                break
            if len(self._buffer) < length:
                break
            frames.append(bytes(self._buffer[:length]))
            del self._buffer[:length]
        return frames
