"""INDI frontend: speaks the INDI XML protocol on TCP (default 7624).

KStars/Ekos can connect directly, or chain it into an indiserver with other devices:
`indiserver "SkyWander Mount"@raspberrypi:7624 indi_asi_ccd`.
"""

import asyncio
import contextlib
import logging
from collections.abc import Mapping
from typing import Any

from skywander.adapters.indi.device import IndiMountDevice
from skywander.adapters.indi.stream import XmlStreamParser
from skywander.adapters.tcp import TcpServer
from skywander.application.service import MountService

log = logging.getLogger(__name__)


class IndiFrontend:
    name = "indi"

    def __init__(self, host: str = "0.0.0.0", port: int = 7624, poll_interval: float = 1.0):
        self._server = TcpServer("indi", host, port, self._serve)
        self._poll_interval = poll_interval
        self._device: IndiMountDevice | None = None
        self._writers: set[asyncio.StreamWriter] = set()
        self._poller: asyncio.Task[None] | None = None

    @property
    def port(self) -> int:
        return self._server.port

    async def start(self, mount: MountService) -> None:
        self._device = IndiMountDevice(mount)
        await self._server.start()
        self._poller = asyncio.create_task(self._poll())

    async def stop(self) -> None:
        if self._poller is not None:
            self._poller.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._poller
        await self._server.stop()

    async def _broadcast(self, messages: list[str]) -> None:
        if not messages:
            return
        payload = "\n".join(messages).encode() + b"\n"
        for writer in list(self._writers):
            try:
                writer.write(payload)
                await writer.drain()
            except ConnectionError:
                self._writers.discard(writer)

    async def _poll(self) -> None:
        assert self._device is not None
        while True:
            await asyncio.sleep(self._poll_interval)
            if self._writers:
                await self._broadcast(self._device.poll())

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        assert self._device is not None
        parser = XmlStreamParser()
        self._writers.add(writer)
        try:
            while data := await reader.read(4096):
                for element in parser.feed(data.decode("utf-8", errors="replace")):
                    await self._broadcast(self._device.handle(element))
        finally:
            self._writers.discard(writer)


def create(settings: Mapping[str, Any]) -> IndiFrontend:
    return IndiFrontend(
        host=str(settings.get("host", "0.0.0.0")),
        port=int(settings.get("port", 7624)),
        poll_interval=float(settings.get("poll_interval", 1.0)),
    )
