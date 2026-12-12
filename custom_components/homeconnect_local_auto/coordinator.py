"""Own one independent connection worker per config entry."""

from __future__ import annotations

import asyncio
import logging
import socket
from asyncio import sleep
from random import uniform
from typing import TYPE_CHECKING

from aiohttp import ClientError, WSServerHandshakeError
from homeassistant.const import CONF_DEVICE_ID, CONF_HOST
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeconnect_websocket.errors import AuthenticationError, HomeConnectError

from .connection import LocalAppliance as HomeAppliance
from .const import CONF_AES_IV, CONF_PSK
from .observability import lifecycle

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeconnect_websocket import DeviceDescription

    from . import HCConfigEntry

_LOGGER = logging.getLogger(__name__)
INITIAL_RETRY_DELAY = 5
MAX_RETRY_DELAY = 300
STABLE_CONNECTION_TIME = 60


def _failure_name(error: Exception) -> str:
    """Classify a failure without including hostnames, keys or protocol data."""
    cause = error.__cause__ or error
    if isinstance(error, AuthenticationError):
        return "authentication"
    if isinstance(cause, TimeoutError):
        return "timeout"
    if isinstance(cause, WSServerHandshakeError):
        return "websocket_handshake"
    if isinstance(cause, socket.gaierror) or isinstance(
        getattr(cause, "os_error", None), socket.gaierror
    ):
        return "dns"
    if isinstance(cause, ConnectionRefusedError) or isinstance(
        getattr(cause, "os_error", None), ConnectionRefusedError
    ):
        return "connection_refused"
    return type(error).__name__


class HomeConnectCoordinator(DataUpdateCoordinator[None]):
    """Publish availability after successful initialization."""

    config_entry: HCConfigEntry
    connected = False
    last_failure: str | None = None
    last_initialized: float | None = None
    next_retry: float | None = None
    retry_count = 0

    def __init__(
        self, hass: HomeAssistant, config_entry: HCConfigEntry, description: DeviceDescription
    ) -> None:
        if not description["info"]:
            msg = "Appliance has no device info"
            raise ConfigEntryError(msg)
        super().__init__(
            hass,
            _LOGGER,
            name=description["info"].get("model", config_entry.title),
            config_entry=config_entry,
        )
        self.appliance = HomeAppliance(
            description=description,
            host=config_entry.data[CONF_HOST],
            app_name="Homeassistant",
            app_id=config_entry.data[CONF_DEVICE_ID],
            psk64=config_entry.data[CONF_PSK],
            iv64=config_entry.data.get(CONF_AES_IV),
        )
        self._worker: asyncio.Task | None = None
        self._close_lock = asyncio.Lock()
        self._closed = False
        self.lifecycle = lifecycle(hass, config_entry.entry_id)
        self._attempts = 0

    def start(self) -> None:
        """Start the worker once, without blocking Home Assistant setup."""
        if self._worker is None and not self._closed:
            self._worker = self.config_entry.async_create_background_task(
                self.hass, self._connect(), "homeconnect_local_auto connection"
            )

    async def close(self, reason: str = "intentional_unload") -> None:
        """Cancel the entry's worker before disposing of the socket."""
        async with self._close_lock:
            if self._closed:
                return
            self.lifecycle.last_disconnect_reason = reason
            self.lifecycle.event(reason)
            if self._worker is not None:
                self._worker.cancel()
                await asyncio.gather(self._worker, return_exceptions=True)
            await self.appliance.close()
            self._closed = True

    def _set_connected(self, *, connected: bool) -> None:
        if self.connected != connected:
            self.connected = connected
            self.async_set_updated_data(None)

    async def _connect(self) -> None:
        retry_delay = INITIAL_RETRY_DELAY
        last_warning = float("-inf")
        while True:
            initialized = False
            try:
                if self._attempts:
                    self.lifecycle.reconnect_attempts += 1
                    self.lifecycle.event("reconnect_attempt")
                self._attempts += 1
                await self.appliance.connect()
                if not self.appliance.connected:
                    self.last_failure = "disconnected_during_initialization"
                else:
                    initialized = True
                    self.lifecycle.successful_connections += 1
                    self.lifecycle.event(
                        "reconnected" if self._attempts > 1 else "connected"
                    )
                    self.last_initialized = self.hass.loop.time()
                    self._set_connected(connected=True)
                    await self.appliance.wait_disconnected()
                    self.last_failure = "connection_lost"
                    if self.hass.loop.time() - self.last_initialized >= STABLE_CONNECTION_TIME:
                        retry_delay = INITIAL_RETRY_DELAY
                        self.retry_count = 0
            except (
                ClientError,
                HomeConnectError,
                OSError,
                ValueError,
                LookupError,
                TypeError,
            ) as err:
                self.last_failure = _failure_name(err)
            finally:
                self._set_connected(connected=False)
                await self.appliance.disconnect()

            if initialized:
                self.lifecycle.unexpected_disconnects += 1
                self.lifecycle.event("transport_disconnect")
            else:
                self.lifecycle.initialization_failures += 1
                self.lifecycle.event("initialization_failure")
            self.lifecycle.last_disconnect_reason = self.last_failure
            now = self.hass.loop.time()
            if now - last_warning >= MAX_RETRY_DELAY:
                self.logger.warning(
                    "Local appliance connection interrupted (%s)", self.last_failure
                )
                last_warning = now
            self.retry_count += 1
            delay = uniform(retry_delay * 0.8, retry_delay)  # noqa: S311
            self.next_retry = now + delay
            try:
                await sleep(delay)
            finally:
                self.next_retry = None
            retry_delay = min(retry_delay * 2, MAX_RETRY_DELAY)
