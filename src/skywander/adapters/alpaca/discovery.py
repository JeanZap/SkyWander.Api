"""Alpaca discovery: answer `alpacadiscovery1` broadcasts on UDP 32227 with our HTTP port."""

import asyncio
import json
from typing import Any

DISCOVERY_PORT = 32227
DISCOVERY_MESSAGE = b"alpacadiscovery1"


class DiscoveryProtocol(asyncio.DatagramProtocol):
    def __init__(self, alpaca_port: int) -> None:
        self._reply = json.dumps({"AlpacaPort": alpaca_port}).encode()
        self._transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        assert isinstance(transport, asyncio.DatagramTransport)
        self._transport = transport

    def datagram_received(self, data: bytes, addr: Any) -> None:
        if data.startswith(DISCOVERY_MESSAGE) and self._transport is not None:
            self._transport.sendto(self._reply, addr)
