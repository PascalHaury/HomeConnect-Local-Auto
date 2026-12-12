"""Bound the pinned WebSocket library's local connection lifecycle."""

from __future__ import annotations

import asyncio
import logging
from functools import partial
from typing import TYPE_CHECKING

from aiohttp import ClientError, ClientSession, ClientTimeout, DummyCookieJar, TraceConfig
from homeconnect_websocket import ConnectionState, HomeAppliance
from homeconnect_websocket.errors import HCConnectionError, NotConnectedError
from homeconnect_websocket.message import Message
from homeconnect_websocket.session import HCSession

if TYPE_CHECKING:
    from types import SimpleNamespace
    from typing import Any

    from aiohttp import TraceRequestRedirectParams
    from homeconnect_websocket import DeviceDescription

CONNECT_TIMEOUT = 10
INITIALIZATION_TIMEOUT = 40
REQUEST_TIMEOUT = 5
CLOSE_TIMEOUT = 3

# The library logs entire protocol frames, including identification and payloads.
_PROTOCOL_LOGGER = logging.getLogger(f"{__name__}.protocol")
_PROTOCOL_LOGGER.setLevel(logging.CRITICAL + 1)
_PROTOCOL_LOGGER.addHandler(logging.NullHandler())
_PROTOCOL_LOGGER.propagate = False


async def _reject_redirect(
    _session: ClientSession, _context: SimpleNamespace, params: TraceRequestRedirectParams
) -> None:
    """Keep local connections at the configured address."""
    params.response.close()
    msg = "Appliance WebSocket returned a redirect"
    raise ClientError(msg)


class LocalSession(HCSession):
    """Reuse the protocol and crypto while keeping retries and cleanup local."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.disconnected = asyncio.Event()

    async def connect(self) -> None:
        """Open a fresh attempt and clear the previous disconnect signal."""
        self.disconnected.clear()
        await super().connect()

    async def _wrap_recv_loop(self) -> None:
        try:
            await super()._wrap_recv_loop()
        except HCConnectionError:
            pass
        finally:
            # A decoder or transport failure can stop the receiver before the
            # library notices the WebSocket has gone away.
            self.disconnected.set()

    async def send(self, message: Message) -> None:
        """Bound writes and signal transport failure to the connection owner."""
        self._check_ready_to_send()
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                await super().send(message)
        except (ClientError, HCConnectionError, TimeoutError):
            self.disconnected.set()
            raise

    async def send_sync(
        self,
        send_message: Message,
        timeout: float = REQUEST_TIMEOUT,  # noqa: ASYNC109
    ) -> Message:
        """Bound the complete request, including the write and lock waits."""
        self._check_ready_to_send()
        try:
            async with asyncio.timeout(timeout):
                return await super().send_sync(send_message, timeout=timeout)
        except (ClientError, HCConnectionError):
            self.disconnected.set()
            raise

    def _check_ready_to_send(self) -> None:
        if self.disconnected.is_set() or self.connection_state not in (
            ConnectionState.HANDSHAKE,
            ConnectionState.CONNECTED,
        ):
            raise NotConnectedError

    async def close(self) -> None:
        """Stop protocol workers, release request waiters and close even after errors."""
        self.disconnected.set()
        self.connection_state = ConnectionState.CLOSING
        # The pinned TaskManager only supports waiting (up to 20 seconds) before
        # cancelling. These are the library-owned tasks for this appliance alone.
        tasks = self._task_manager._tasks | self._task_manager._background_tasks  # noqa: SLF001
        for task in tasks:
            task.cancel()
        try:
            await self._reset()
        finally:
            try:
                if tasks:
                    await asyncio.gather(*tasks, return_exceptions=True)
            finally:
                try:
                    async with asyncio.timeout(CLOSE_TIMEOUT):
                        await self._socket.close()
                except TimeoutError:
                    # aiohttp aborts the underlying connection when close is cancelled.
                    pass
                finally:
                    self.connection_state = ConnectionState.CLOSED


class LocalAppliance(HomeAppliance):
    """Preserve the library's entities and require successful initialization."""

    def __init__(  # noqa: PLR0913
        self,
        *,
        description: DeviceDescription,
        host: str,
        app_name: str,
        app_id: str,
        psk64: str,
        iv64: str | None = None,
    ) -> None:
        super().__init__(
            description,
            host,
            app_name,
            app_id,
            psk64,
            iv64,
            logger=_PROTOCOL_LOGGER,
            reconect=False,
        )
        self._http = self._new_http_session()
        self._local_host = host
        self._session_for_host = partial(
            LocalSession,
            app_name=app_name,
            app_id=app_id,
            psk64=psk64,
            iv64=iv64,
            message_handler=self._message_handler,
            logger=_PROTOCOL_LOGGER,
            task_manager=self._task_manager,
        )
        self.session = self._session_for_host(host, aiohttp_session=self._http)

    @staticmethod
    def _new_http_session() -> ClientSession:
        trace = TraceConfig()
        trace.on_request_redirect.append(_reject_redirect)
        return ClientSession(
            timeout=ClientTimeout(total=CONNECT_TIMEOUT, connect=CONNECT_TIMEOUT),
            trace_configs=[trace],
            cookie_jar=DummyCookieJar(),
        )

    def set_disconnected_host(self, host: str) -> None:
        """Replace the closed session while preserving entities and the HTTP client."""
        self._local_host = host
        if not self._http.closed:
            self.session = self._session_for_host(host, aiohttp_session=self._http)

    @property
    def connected(self) -> bool:
        """Report whether the protocol is connected and its receiver is alive."""
        return self.session.connected and not self.session.disconnected.is_set()

    async def connect(self) -> None:
        """Initialize once under an end-to-end deadline."""
        if self._http.closed:
            self._http = self._new_http_session()
            self.session = self._session_for_host(self._local_host, aiohttp_session=self._http)
        async with asyncio.timeout(INITIALIZATION_TIMEOUT):
            await super().connect()
            async with self.callback_manager:
                for resource in ("/ro/allDescriptionChanges", "/ro/allMandatoryValues"):
                    response = await self.session.send_sync(Message(resource=resource))
                    if response.data is None:
                        continue
                    if not isinstance(response.data, list):
                        msg = "Invalid appliance initialization response"
                        raise TypeError(msg)
                    await self._update_entities(response.data)

    async def wait_disconnected(self) -> None:
        """Wait for the receiver or a write to detect connection loss."""
        await self.session.disconnected.wait()

    async def disconnect(self) -> None:
        """Clean up the current attempt while retaining entity objects."""
        try:
            await self.session.close()
        except BaseException:
            # Discard the connector if graceful cleanup failed or was cancelled.
            await self._http.close()
            raise

    async def close(self) -> None:
        """Dispose of the appliance and its HTTP connector."""
        try:
            await self.disconnect()
        finally:
            await self._http.close()
