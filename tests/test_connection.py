"""Exercise the pinned protocol through a synthetic local WebSocket server."""

from __future__ import annotations

import asyncio
import ssl
from base64 import urlsafe_b64encode
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock

import pytest
from aiohttp import ClientError, web
from custom_components.homeconnect_local_auto import connection
from homeconnect_websocket import hc_socket
from homeconnect_websocket.errors import DisconnectedError
from homeconnect_websocket.message import Message

from .const import DEVICE_DESCRIPTION

if TYPE_CHECKING:
    from aiohttp.pytest_plugin import AiohttpServer
    from yarl import URL

pytestmark = pytest.mark.usefixtures("socket_enabled")


@pytest.fixture
def local_tls_psk() -> tuple[ssl.SSLContext, str]:
    """Build a TLS PSK endpoint using synthetic key material."""
    key = b"synthetic-websocket-test-key"
    ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_context.maximum_version = ssl.TLSVersion.TLSv1_2
    ssl_context.set_ciphers("PSK")
    ssl_context.set_psk_server_callback(lambda _: key)
    return ssl_context, urlsafe_b64encode(key).decode()


async def test_failed_reset_drains_tasks_and_rebuilds_transport(
    monkeypatch: pytest.MonkeyPatch, local_tls_psk: tuple[ssl.SSLContext, str]
) -> None:
    """A failed reset still joins cancelled tasks and discards the old connector."""
    _, psk64 = local_tls_psk
    appliance = connection.LocalAppliance(
        description=DEVICE_DESCRIPTION,
        host="192.0.2.1",
        app_name="test",
        app_id="test",
        psk64=psk64,
    )
    old_session = appliance.session
    old_http = appliance._http
    task = asyncio.create_task(asyncio.Event().wait())
    old_session._task_manager._background_tasks.add(task)
    socket_close = AsyncMock()
    monkeypatch.setattr(old_session._socket, "close", socket_close)
    monkeypatch.setattr(old_session, "_reset", AsyncMock(side_effect=OSError("reset failed")))
    try:
        with pytest.raises(OSError, match="reset failed"):
            await appliance.disconnect()
        assert task.cancelled()
        old_session._task_manager._background_tasks.remove(task)
        socket_close.assert_awaited_once()
        assert old_http.closed

        connect = AsyncMock(side_effect=ConnectionRefusedError)
        monkeypatch.setattr(connection.LocalSession, "connect", connect)
        with pytest.raises(ConnectionRefusedError):
            await appliance.connect()
        assert appliance.session is not old_session
        assert not appliance._http.closed
        connect.assert_awaited_once()
    finally:
        await appliance.close()
    assert appliance._http.closed


async def test_protocol_initialize_request_and_remote_close(  # noqa: PLR0915
    aiohttp_server: AiohttpServer,
    monkeypatch: pytest.MonkeyPatch,
    local_tls_psk: tuple[ssl.SSLContext, str],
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
    ssl_context, psk64 = local_tls_psk
    server = await aiohttp_server(app, ssl=ssl_context)

    def ws_url(_host: str, **_kwargs: bool) -> URL:
        return server.make_url("/homeconnect").with_scheme("wss")

    monkeypatch.setattr(hc_socket, "_make_url", ws_url)
    appliance = connection.LocalAppliance(
        description=DEVICE_DESCRIPTION,
        host="localhost",
        app_name="test",
        app_id="test",
        psk64=psk64,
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

            old_session = appliance.session
            entity_objects = tuple(appliance.entities.values())
            appliance.set_disconnected_host("2001:db8::2")
            assert appliance.session is not old_session
            assert tuple(appliance.entities.values()) == entity_objects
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


async def test_local_websocket_refuses_redirect(
    aiohttp_server: AiohttpServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unexpected HTTP response cannot move local traffic to another URL."""
    redirected = False

    async def redirect(_request: web.Request) -> web.Response:
        return web.Response(status=302, headers={"Location": "/other"})

    async def other(_request: web.Request) -> web.Response:
        nonlocal redirected
        redirected = True
        return web.Response(status=500)

    app = web.Application()
    app.router.add_get("/homeconnect", redirect)
    app.router.add_get("/other", other)
    server = await aiohttp_server(app)

    def ws_url(_host: str, **_kwargs: bool) -> URL:
        return server.make_url("/homeconnect").with_scheme("ws")

    monkeypatch.setattr(hc_socket, "_make_url", ws_url)
    appliance = connection.LocalAppliance(
        description=DEVICE_DESCRIPTION, host="localhost", app_name="test", app_id="test", psk64=""
    )
    try:
        with pytest.raises(ClientError, match="returned a redirect"):
            await appliance.connect()
        assert not redirected
    finally:
        await appliance.close()
