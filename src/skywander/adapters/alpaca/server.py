"""Alpaca HTTP API (device + management) on aiohttp."""

import itertools
import logging
from typing import Any

from aiohttp import web

from skywander import __version__
from skywander.adapters.alpaca.telescope import (
    AlpacaError,
    AlpacaTelescope,
    MissingParameter,
    Parameters,
    UnknownMember,
)
from skywander.application.service import MountService

log = logging.getLogger(__name__)

UNIQUE_ID = "6f1c7a52-2b9e-4f0f-9d43-5a1f2f5c0a01"
_server_transactions = itertools.count(1)


def _client_transaction(params: Parameters) -> int:
    try:
        return max(0, int(params.text("ClientTransactionID")))
    except (MissingParameter, ValueError):
        return 0


def _reply(params: Parameters, value: Any = None, error: AlpacaError | None = None,
           include_value: bool = True) -> web.Response:
    body: dict[str, Any] = {
        "ClientTransactionID": _client_transaction(params),
        "ServerTransactionID": next(_server_transactions),
        "ErrorNumber": error.number if error else 0,
        "ErrorMessage": error.message if error else "",
    }
    if include_value and error is None:
        body["Value"] = value
    return web.json_response(body)


def build_app(mount: MountService) -> web.Application:
    telescope = AlpacaTelescope(mount)

    async def device_get(request: web.Request) -> web.Response:
        params = Parameters(dict(request.query))
        return _handle(lambda: telescope.get(request.match_info["member"].lower(), params),
                       params, include_value=True)

    async def device_put(request: web.Request) -> web.Response:
        form = await request.post()
        params = Parameters({key: str(value) for key, value in form.items()})
        member = request.match_info["member"].lower()
        # Only the `action` member returns a value; the other PUT members return none.
        return _handle(lambda: telescope.put(member, params), params,
                       include_value=member == "action")

    def _handle(action: Any, params: Parameters, include_value: bool) -> web.Response:
        try:
            value = action()
        except UnknownMember as error:
            return web.Response(status=400, text=f"unknown member {error}")
        except MissingParameter as error:
            return web.Response(status=400, text=f"missing parameter {error}")
        except AlpacaError as error:
            return _reply(params, error=error)
        except Exception as error:
            log.exception("alpaca request failed")
            return _reply(params, error=AlpacaError(0x500, str(error)))
        return _reply(params, value, include_value=include_value)

    async def api_versions(request: web.Request) -> web.Response:
        return _reply(Parameters(dict(request.query)), [1])

    async def description(request: web.Request) -> web.Response:
        return _reply(Parameters(dict(request.query)), {
            "ServerName": "SkyWander", "Manufacturer": "SkyWander",
            "ManufacturerVersion": __version__, "Location": "",
        })

    async def configured_devices(request: web.Request) -> web.Response:
        return _reply(Parameters(dict(request.query)), [{
            "DeviceName": "SkyWander Mount", "DeviceType": "Telescope",
            "DeviceNumber": 0, "UniqueID": UNIQUE_ID,
        }])

    app = web.Application()
    app.router.add_get("/api/v1/telescope/0/{member}", device_get)
    app.router.add_put("/api/v1/telescope/0/{member}", device_put)
    app.router.add_get("/management/apiversions", api_versions)
    app.router.add_get("/management/v1/description", description)
    app.router.add_get("/management/v1/configureddevices", configured_devices)
    return app
