"""Exercise the pinned protocol through a synthetic local WebSocket server."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
from aiohttp import web
from custom_components.homeconnect_ws import connection
from homeconnect_websocket import hc_socket
from homeconnect_websocket.errors import DisconnectedError
from homeconnect_websocket.message import Message

from .const import DEVICE_DESCRIPTION

if TYPE_CHECKING:
    from aiohttp.pytest_plugin import AiohttpServer
    from yarl import URL

pytestmark = pytest.mark.usefixtures("socket_enabled")


async def test_protocol_initialize_request_and_remote_close(  # noqa: PLR0915
    aiohttp_server: AiohttpServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Initialize on the real protocol path and release an in-flight request on close."""
    pending_request = asyncio.Event()
    serve_close = asyncio.Event()
    initialized = []

    async def handle(request: web.Request) -> web.WebSocketResponse:
        websocket = web.WebSocketResponse()
        await websocket.prepare(request)
        await websocket.send_json(
            {
                "sID": 1,
                "msgID": 1,
                "resource": "/ei/initialValues",
                "version": 1,
                "action": "POST",
                "data": [{"edMsgID": 2}],
            }
        )
        async for message in websocket:
            data = message.json()
            resource = data["resource"]
            if resource == "/test/timeout":
                continue
            if resource == "/test/noResponse":
                pending_request.set()
                await serve_close.wait()
                await websocket.close()
                break
            if data["action"] != "GET":
                continue
            result = []
            if resource == "/ci/services":
                result = [{"service": "ci", "version": 3}]
            elif resource.startswith("/ro/"):
                initialized.append(resource)
            await websocket.send_json(
                {
                    "sID": data["sID"],
                    "msgID": data["msgID"],
                    "resource": resource,
                    "version": data["version"],
                    "action": "RESPONSE",
                    "data": result,
                }
            )
        return websocket

    app = web.Application()
    app.router.add_get("/homeconnect", handle)
    server = await aiohttp_server(app)

    def ws_url(_host: str, **_kwargs: bool) -> URL:
        return server.make_url("/homeconnect").with_scheme("ws")

    monkeypatch.setattr(hc_socket, "_make_url", ws_url)
    appliance = connection.LocalAppliance(
        description=DEVICE_DESCRIPTION, host="localhost", app_name="test", app_id="test", psk64=""
    )
    try:
        async with asyncio.timeout(3):
            await appliance.connect()
            assert appliance.connected
            assert initialized == ["/ro/allDescriptionChanges", "/ro/allMandatoryValues"]

            with pytest.raises(TimeoutError):
                await appliance.session.send_sync(Message(resource="/test/timeout"), timeout=0.05)
            assert not appliance.session._response_queues

            request_task = asyncio.create_task(
                appliance.session.send_sync(Message(resource="/test/noResponse"))
            )
            await pending_request.wait()
            serve_close.set()
            await appliance.wait_disconnected()
            assert not appliance.connected
            await appliance.disconnect()
            with pytest.raises(DisconnectedError):
                await request_task

            await appliance.connect()
            assert appliance.connected
            assert initialized.count("/ro/allMandatoryValues") == 2
    finally:
        serve_close.set()
        await appliance.close()
    assert appliance._http.closed
    assert not appliance._task_manager._tasks
    assert not appliance._task_manager._background_tasks


async def test_websocket_upgrade_timeout_closes_resources(
    aiohttp_server: AiohttpServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Timeout when HTTP never upgrades, then release the appliance connector."""
    release = asyncio.Event()

    async def stalled(_request: web.Request) -> web.Response:
        await release.wait()
        return web.Response(status=503)

    app = web.Application()
    app.router.add_get("/homeconnect", stalled)
    server = await aiohttp_server(app)

    def ws_url(_host: str, **_kwargs: bool) -> URL:
        return server.make_url("/homeconnect").with_scheme("ws")

    monkeypatch.setattr(hc_socket, "_make_url", ws_url)
    monkeypatch.setattr(connection, "CONNECT_TIMEOUT", 0.05)
    appliance = connection.LocalAppliance(
        description=DEVICE_DESCRIPTION, host="localhost", app_name="test", app_id="test", psk64=""
    )
    try:
        async with asyncio.timeout(2):
            with pytest.raises(TimeoutError):
                await appliance.connect()
        assert not appliance.connected
    finally:
        release.set()
        await appliance.close()
    assert appliance._http.closed
