import asyncio
import json
from collections.abc import AsyncIterator

import pytest
from aiohttp.test_utils import TestClient, TestServer
from helpers.fake_mount import FakeMount

from skywander.adapters.alpaca.discovery import DiscoveryProtocol
from skywander.adapters.alpaca.server import build_app
from skywander.application.status import AxisId, GuideDirection, TrackingRate
from skywander.domain.errors import Parked

BASE = "/api/v1/telescope/0"


@pytest.fixture
async def client_and_mount() -> AsyncIterator[tuple[TestClient, FakeMount]]:  # type: ignore[type-arg]
    mount = FakeMount()
    client = TestClient(TestServer(build_app(mount.as_service())))
    await client.start_server()
    yield client, mount
    await client.close()


async def get(client: TestClient, member: str, **params: str) -> dict:  # type: ignore[type-arg]
    response = await client.get(f"{BASE}/{member}", params={"ClientTransactionID": "7", **params})
    assert response.status == 200
    return dict(await response.json())


async def put(client: TestClient, member: str, **form: str) -> dict:  # type: ignore[type-arg]
    response = await client.put(f"{BASE}/{member}", data={"ClientTransactionID": "7", **form})
    assert response.status == 200
    return dict(await response.json())


async def test_connected_reports_true_and_echoes_transaction(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, _ = client_and_mount
    body = await get(client, "connected")
    assert body["Value"] is True
    assert body["ErrorNumber"] == 0
    assert body["ClientTransactionID"] == 7
    assert body["ServerTransactionID"] >= 1


async def test_coordinates_are_j2000_hours(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, _ = client_and_mount
    assert (await get(client, "rightascension"))["Value"] == pytest.approx(12.5)
    assert (await get(client, "declination"))["Value"] == pytest.approx(-30.5)
    assert (await get(client, "equatorialsystem"))["Value"] == 2


async def test_slew_async_calls_goto(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, mount = client_and_mount
    body = await put(client, "slewtocoordinatesasync", RightAscension="1.5", Declination="-10")
    assert body["ErrorNumber"] == 0
    name, (target,) = mount.calls[-1]
    assert name == "goto"
    assert target.ra == pytest.approx(22.5)


async def test_slew_while_parked_returns_parked_error(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, mount = client_and_mount
    mount.fail_with = Parked()
    body = await put(client, "slewtocoordinatesasync", RightAscension="1", Declination="0")
    assert body["ErrorNumber"] == 0x408


async def test_tracking_and_rate(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, mount = client_and_mount
    await put(client, "tracking", Tracking="true")
    await put(client, "trackingrate", TrackingRate="1")
    assert mount.calls == [("set_tracking", (True,)),
                           ("set_tracking_rate", (TrackingRate.LUNAR,))]


async def test_pulse_guide_and_move_axis(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, mount = client_and_mount
    await put(client, "pulseguide", Direction="3", Duration="500")
    await put(client, "moveaxis", Axis="1", Rate="0.5")
    assert mount.calls == [("pulse_guide", (GuideDirection.WEST, 500)),
                           ("move_axis", (AxisId.SECONDARY, 0.5))]


async def test_form_keys_are_case_insensitive(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, mount = client_and_mount
    await put(client, "tracking", tracking="False")
    assert mount.calls == [("set_tracking", (False,))]


async def test_invalid_value_is_reported(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, mount = client_and_mount
    body = await put(client, "pulseguide", Direction="9", Duration="500")
    assert body["ErrorNumber"] == 0x401
    assert mount.calls == []


async def test_unset_target_is_value_not_set(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, _ = client_and_mount
    assert (await get(client, "targetrightascension"))["ErrorNumber"] == 0x402


async def test_unknown_member_is_http_400(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, _ = client_and_mount
    response = await client.get(f"{BASE}/teleport")
    assert response.status == 400


async def test_unimplemented_member(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, _ = client_and_mount
    assert (await get(client, "aperturearea"))["ErrorNumber"] == 0x400


async def test_axis_rates_and_can_move_axis(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, _ = client_and_mount
    assert (await get(client, "canmoveaxis", Axis="0"))["Value"] is True
    assert (await get(client, "canmoveaxis", Axis="2"))["Value"] is False
    rates = (await get(client, "axisrates", Axis="0"))["Value"]
    assert rates == [{"Minimum": 0.0, "Maximum": 3.0}]


async def test_management_lists_one_telescope(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, _ = client_and_mount
    response = await client.get("/management/v1/configureddevices")
    devices = (await response.json())["Value"]
    assert [(d["DeviceType"], d["DeviceNumber"]) for d in devices] == [("Telescope", 0)]
    versions = await (await client.get("/management/apiversions")).json()
    assert versions["Value"] == [1]


async def test_discovery_replies_with_port() -> None:
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(
        lambda: DiscoveryProtocol(alpaca_port=11111), local_addr=("127.0.0.1", 0)
    )
    port = transport.get_extra_info("sockname")[1]
    replies: asyncio.Queue[bytes] = asyncio.Queue()

    class Client(asyncio.DatagramProtocol):
        def datagram_received(self, data: bytes, addr: object) -> None:
            replies.put_nowait(data)

    client, _ = await loop.create_datagram_endpoint(Client, remote_addr=("127.0.0.1", port))
    try:
        client.sendto(b"alpacadiscovery1")
        reply = await asyncio.wait_for(replies.get(), 1)
        assert json.loads(reply) == {"AlpacaPort": 11111}
    finally:
        client.close()
        transport.close()
