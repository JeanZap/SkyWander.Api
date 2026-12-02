"""Stellarium binary telescope protocol frontend."""

import asyncio
import contextlib
import logging
import time
from collections.abc import Mapping
from typing import Any

from skywander.adapters.stellarium.protocol import (
    GOTO_FRAME_SIZE,
    MESSAGE_GOTO,
    FrameReader,
    decode_goto,
    encode_position,
    frame_type,
)
from skywander.adapters.tcp import TcpServer
from skywander.application.service import MountService
from skywander.domain.errors import MountError

log = logging.getLogger(__name__)


class StellariumFrontend:
    name = "stellarium"

    def __init__(self, host: str = "0.0.0.0", port: int = 10000, report_interval: float = 0.5):
        self._server = TcpServer("stellarium", host, port, self._serve)
        self._report_interval = report_interval
        self._mount: MountService | None = None

    @property
    def port(self) -> int:
        return self._server.port

    async def start(self, mount: MountService) -> None:
        self._mount = mount
        await self._server.start()

    async def stop(self) -> None:
        await self._server.stop()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        reporter = asyncio.create_task(self._report(writer))
        try:
            await self._receive(reader)
        finally:
            reporter.cancel()
            with contextlib.suppress(asyncio.CancelledError, ConnectionError):
                await reporter

    async def _receive(self, reader: asyncio.StreamReader) -> None:
        frames = FrameReader()
        while data := await reader.read(1024):
            for frame in frames.feed(data):
                if frame_type(frame) == MESSAGE_GOTO and len(frame) >= GOTO_FRAME_SIZE:
                    self._goto(frame)

    def _goto(self, frame: bytes) -> None:
        assert self._mount is not None
        target = decode_goto(frame)
        try:
            self._mount.goto(target)
        except MountError as error:
            log.warning(
                "stellarium goto RA %.4f Dec %.4f refused: %s", target.ra, target.dec, error
            )

    async def _report(self, writer: asyncio.StreamWriter) -> None:
        assert self._mount is not None
        while True:
            status = self._mount.status()
            writer.write(encode_position(status.icrs, time_us=int(time.time() * 1e6)))
            await writer.drain()
            await asyncio.sleep(self._report_interval)


def create(settings: Mapping[str, Any]) -> StellariumFrontend:
    return StellariumFrontend(
        host=str(settings.get("host", "0.0.0.0")),
        port=int(settings.get("port", 10000)),
        report_interval=float(settings.get("report_interval", 0.5)),
    )
