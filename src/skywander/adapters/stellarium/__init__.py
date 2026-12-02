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
from skywander.application.service import MountService
from skywander.domain.errors import MountError

log = logging.getLogger(__name__)


class StellariumFrontend:
    name = "stellarium"

    def __init__(self, host: str = "0.0.0.0", port: int = 10000, report_interval: float = 0.5):
        self._host = host
        self._port = port
        self._report_interval = report_interval
        self._server: asyncio.Server | None = None
        self._mount: MountService | None = None
        self._clients: set[asyncio.Task[None]] = set()

    @property
    def port(self) -> int:
        assert self._server is not None
        return int(self._server.sockets[0].getsockname()[1])

    async def start(self, mount: MountService) -> None:
        self._mount = mount
        self._server = await asyncio.start_server(self._accept, self._host, self._port)
        log.info("stellarium protocol listening on %s:%d", self._host, self.port)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        for task in list(self._clients):
            task.cancel()
        for task in list(self._clients):
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._clients.add(task)
        peer = writer.get_extra_info("peername")
        log.info("stellarium client %s connected", peer)
        reporter = asyncio.create_task(self._report(writer))
        try:
            await self._receive(reader)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            reporter.cancel()
            with contextlib.suppress(asyncio.CancelledError, ConnectionError):
                await reporter
            writer.close()
            self._clients.discard(task)
            log.info("stellarium client %s disconnected", peer)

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
            log.warning("stellarium goto RA %.4f Dec %.4f refused: %s",
                        target.ra, target.dec, error)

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
