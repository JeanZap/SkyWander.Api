"""ASCOM Alpaca frontend (HTTP 11111 + UDP discovery 32227)."""

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

from aiohttp import web

from skywander.adapters.alpaca.discovery import DISCOVERY_PORT, DiscoveryProtocol
from skywander.adapters.alpaca.server import build_app
from skywander.application.service import MountService

log = logging.getLogger(__name__)


class AlpacaFrontend:
    name = "alpaca"

    def __init__(self, host: str = "0.0.0.0", port: int = 11111, discovery: bool = True):
        self._host = host
        self._port = port
        self._discovery = discovery
        self._runner: web.AppRunner | None = None
        self._discovery_transport: asyncio.BaseTransport | None = None

    async def start(self, mount: MountService) -> None:
        self._runner = web.AppRunner(build_app(mount), access_log=None)
        await self._runner.setup()
        await web.TCPSite(self._runner, self._host, self._port).start()
        log.info("alpaca listening on %s:%d", self._host, self._port)
        if self._discovery:
            try:
                loop = asyncio.get_running_loop()
                self._discovery_transport, _ = await loop.create_datagram_endpoint(
                    lambda: DiscoveryProtocol(self._port),
                    local_addr=("0.0.0.0", DISCOVERY_PORT),
                    allow_broadcast=True,
                )
            except OSError as error:
                log.warning("alpaca discovery unavailable: %s", error)

    async def stop(self) -> None:
        if self._discovery_transport is not None:
            self._discovery_transport.close()
        if self._runner is not None:
            await self._runner.cleanup()


def create(settings: Mapping[str, Any]) -> AlpacaFrontend:
    return AlpacaFrontend(
        host=str(settings.get("host", "0.0.0.0")),
        port=int(settings.get("port", 11111)),
        discovery=bool(settings.get("discovery", True)),
    )
