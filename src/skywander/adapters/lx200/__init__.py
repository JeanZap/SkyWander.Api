"""LX200 TCP frontend (port 9999 by default)."""

import asyncio
from collections.abc import Mapping
from typing import Any

from skywander.adapters.lx200.commands import CommandSplitter, Lx200Session
from skywander.adapters.tcp import TcpServer
from skywander.application.service import MountService


class Lx200Frontend:
    name = "lx200"

    def __init__(self, host: str = "0.0.0.0", port: int = 9999) -> None:
        self._server = TcpServer("lx200", host, port, self._serve)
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
        assert self._mount is not None
        session = Lx200Session(self._mount)
        splitter = CommandSplitter()
        while data := await reader.read(256):
            replies = [session.handle(command) for command in splitter.feed(data)]
            payload = "".join(reply for reply in replies if reply is not None)
            if payload:
                writer.write(payload.encode("ascii", errors="replace"))
                await writer.drain()


def create(settings: Mapping[str, Any]) -> Lx200Frontend:
    return Lx200Frontend(
        host=str(settings.get("host", "0.0.0.0")), port=int(settings.get("port", 9999))
    )
