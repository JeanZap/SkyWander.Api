import xml.etree.ElementTree as ET
from collections.abc import AsyncIterator
from dataclasses import replace

import pytest
from aiohttp.test_utils import TestClient, TestServer
from helpers.fake_mount import FakeMount

from skywander.adapters.alpaca.server import build_app
from skywander.adapters.indi.device import IndiMountDevice
from skywander.adapters.lx200.commands import Lx200Session
from skywander.application.status import AlignmentStatus
from skywander.domain.errors import InvalidRequest
from skywander.domain.pointing_model import ModelTerms

DEVICE = "SkyWander Mount"
BASE = "/api/v1/telescope/0"


# ------------------------------------------------------------------ LX200


def lx200() -> tuple[Lx200Session, FakeMount]:
    mount = FakeMount()
    return Lx200Session(mount.as_service()), mount


@pytest.mark.parametrize("n", range(2, 10))
def test_lx200_align_start(n: int) -> None:
    lx, mount = lx200()
    assert lx.handle(f":A{n}#") == "1"
    assert mount.calls == [("align_start", (n,))]


@pytest.mark.parametrize("command", [":A0#", ":A1#", ":A#", ":Ax#", ":A10#", ":AZ#"])
def test_lx200_align_bad_input_is_refused(command: str) -> None:
    lx, mount = lx200()
    assert lx.handle(command) == "0"
    assert mount.calls == []


def test_lx200_align_add_and_clear() -> None:
    lx, mount = lx200()
    assert lx.handle(":A+#") == "1"
    assert lx.handle(":AC#") == "1"
    assert mount.names() == ["align_add_star", "align_clear"]


def test_lx200_align_refusal_replies_zero() -> None:
    lx, mount = lx200()
    mount.fail_with = InvalidRequest("no session")
    assert lx.handle(":A+#") == "0"
    assert lx.handle(":A3#") == "0"
    assert lx.handle(":AC#") == "0"


# ------------------------------------------------------------------ INDI


def indi() -> tuple[IndiMountDevice, FakeMount]:
    mount = FakeMount()
    return IndiMountDevice(mount.as_service()), mount


def send(dev: IndiMountDevice, xml: str) -> list[ET.Element]:
    return [ET.fromstring(reply) for reply in dev.handle(ET.fromstring(xml))]


def action(**elements: str) -> str:
    ones = "".join(f'<oneSwitch name="{k}">{v}</oneSwitch>' for k, v in elements.items())
    return f'<newSwitchVector device="{DEVICE}" name="ALIGN_ACTION">{ones}</newSwitchVector>'


def stars(value: float | str) -> str:
    return (f'<newNumberVector device="{DEVICE}" name="ALIGN_STARS">'
            f'<oneNumber name="STARS">{value}</oneNumber></newNumberVector>')


def test_indi_defines_alignment_properties() -> None:
    dev, _ = indi()
    replies = send(dev, '<getProperties version="1.7"/>')
    by_name = {r.get("name"): r for r in replies}
    assert by_name["ALIGN_STARS"].tag == "defNumberVector"
    assert by_name["ALIGN_STARS"].get("group") == "Alignment"
    element = by_name["ALIGN_STARS"][0]
    assert (element.get("min"), element.get("max")) == ("2", "9")
    assert float(element.text or "") == 3
    assert by_name["ALIGN_ACTION"].tag == "defSwitchVector"
    assert by_name["ALIGN_ACTION"].get("rule") == "AtMostOne"
    assert [e.get("name") for e in by_name["ALIGN_ACTION"]] == ["START", "ADD", "CLEAR"]
    assert by_name["ALIGN_STATUS"].tag == "defTextVector"
    assert by_name["ALIGN_STATUS"].get("perm") == "ro"


def test_indi_start_uses_configured_star_count() -> None:
    dev, mount = indi()
    send(dev, stars(5))
    replies = send(dev, action(START="On"))
    assert mount.calls == [("align_start", (5,))]
    assert replies[0].get("state") == "Ok"


def test_indi_default_start_is_three_stars() -> None:
    dev, mount = indi()
    send(dev, action(START="On"))
    assert mount.calls == [("align_start", (3,))]


def test_indi_add_and_clear() -> None:
    dev, mount = indi()
    send(dev, action(ADD="On"))
    send(dev, action(CLEAR="On"))
    assert mount.names() == ["align_add_star", "align_clear"]


def test_indi_all_off_does_nothing() -> None:
    dev, mount = indi()
    send(dev, action(START="Off", ADD="Off"))
    assert mount.calls == []


def test_indi_refusal_is_alert() -> None:
    dev, mount = indi()
    mount.fail_with = InvalidRequest("no session")
    replies = send(dev, action(ADD="On"))
    assert replies[0].get("state") == "Alert"
    assert replies[0].get("message") == "no session"


def test_indi_bad_star_count_is_alert_and_not_stored() -> None:
    dev, mount = indi()
    assert send(dev, stars(12))[0].get("state") == "Alert"
    send(dev, action(START="On"))
    assert mount.calls == [("align_start", (3,))]


@pytest.mark.parametrize("value", ["inf", "-inf", "nan", "1e400"])
def test_indi_non_finite_star_count_is_alert(value: str) -> None:
    dev, mount = indi()
    assert send(dev, stars(value))[0].get("state") == "Alert"
    send(dev, action(START="On"))
    assert mount.calls == [("align_start", (3,))]


def test_indi_status_text_and_poll_broadcast() -> None:
    dev, mount = indi()
    dev.poll(force=True)
    mount.update(alignment=AlignmentStatus(True, 2, 3, True, 4.2, ModelTerms()))
    updates = [ET.fromstring(x) for x in dev.poll()]
    status = next(u for u in updates if u.get("name") == "ALIGN_STATUS")
    values = {e.get("name"): (e.text or "").strip() for e in status}
    assert values == {"STATE": "2/3 stars", "RMS": "4.2 arcsec"}
    assert all(u.get("name") != "ALIGN_STATUS" for u in (ET.fromstring(x) for x in dev.poll()))


def test_indi_status_idle_without_session() -> None:
    dev, mount = indi()
    mount.update(alignment=replace(mount.current.alignment, active=False))
    updates = [ET.fromstring(x) for x in dev.poll(force=True)]
    status = next(u for u in updates if u.get("name") == "ALIGN_STATUS")
    values = {e.get("name"): (e.text or "").strip() for e in status}
    assert values == {"STATE": "idle", "RMS": "-"}


# ------------------------------------------------------------------ Alpaca


@pytest.fixture
async def client_and_mount() -> AsyncIterator[tuple[TestClient, FakeMount]]:  # type: ignore[type-arg]
    mount = FakeMount()
    client = TestClient(TestServer(build_app(mount.as_service())))
    await client.start_server()
    yield client, mount
    await client.close()


async def do_action(client: TestClient, name: str, parameters: str = "") -> dict:  # type: ignore[type-arg]
    response = await client.put(f"{BASE}/action", data={
        "ClientTransactionID": "7", "Action": name, "Parameters": parameters})
    assert response.status == 200
    return dict(await response.json())


async def test_alpaca_supported_actions(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, _ = client_and_mount
    response = await client.get(f"{BASE}/supportedactions")
    body = await response.json()
    assert body["Value"] == ["Align.Start", "Align.AddStar", "Align.Clear"]


async def test_alpaca_start_returns_value(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, mount = client_and_mount
    body = await do_action(client, "Align.Start", "4")
    assert body["ErrorNumber"] == 0
    assert body["Value"] == "ok"
    assert body["ClientTransactionID"] == 7
    assert mount.calls == [("align_start", (4,))]


async def test_alpaca_add_and_clear(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, mount = client_and_mount
    assert (await do_action(client, "Align.AddStar"))["Value"] == "ok"
    assert (await do_action(client, "Align.Clear"))["Value"] == "ok"
    assert mount.names() == ["align_add_star", "align_clear"]


@pytest.mark.parametrize("parameters", ["", "abc", "1", "10", "2.5"])
async def test_alpaca_bad_star_count(client_and_mount, parameters: str) -> None:  # type: ignore[no-untyped-def]
    client, mount = client_and_mount
    body = await do_action(client, "Align.Start", parameters)
    assert body["ErrorNumber"] == 0x401
    assert mount.calls == []


async def test_alpaca_unknown_action(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, mount = client_and_mount
    body = await do_action(client, "Align.Nope")
    assert body["ErrorNumber"] == 0x40C
    assert mount.calls == []


async def test_alpaca_refusal_is_error(client_and_mount) -> None:  # type: ignore[no-untyped-def]
    client, mount = client_and_mount
    mount.fail_with = InvalidRequest("no session")
    body = await do_action(client, "Align.AddStar")
    assert body["ErrorNumber"] == 0x40B  # InvalidOperation
    assert "no session" in body["ErrorMessage"]


@pytest.mark.parametrize(
    ("name", "parameters", "call"),
    [("align.start", "3", "align_start"), ("ALIGN.ADDSTAR", "", "align_add_star"),
     ("align.clear", "", "align_clear")],
)
async def test_alpaca_action_names_are_case_insensitive(  # type: ignore[no-untyped-def]
    client_and_mount, name: str, parameters: str, call: str
) -> None:
    client, mount = client_and_mount
    body = await do_action(client, name, parameters)
    assert body["ErrorNumber"] == 0
    assert mount.names() == [call]
