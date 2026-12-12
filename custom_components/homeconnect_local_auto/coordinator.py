"""Own one independent connection worker per config entry."""

from __future__ import annotations

import asyncio
import logging
import socket
from asyncio import sleep
from ipaddress import ip_address
from random import uniform
from typing import TYPE_CHECKING

from aiohttp import ClientError, WSServerHandshakeError
from homeassistant.const import CONF_DEVICE_ID, CONF_HOST
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeconnect_websocket.errors import AuthenticationError, HomeConnectError

from .connection import LocalAppliance as HomeAppliance
from .const import CONF_AES_IV, CONF_MANUAL_HOST, CONF_PSK
from .discovery import cached_appliance_addresses
from .observability import lifecycle

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from ipaddress import IPv4Address, IPv6Address

    from homeassistant.core import HomeAssistant
    from homeconnect_websocket import DeviceDescription

    from . import HCConfigEntry

_LOGGER = logging.getLogger(__name__)
INITIAL_RETRY_DELAY = 5
MAX_RETRY_DELAY = 300
STABLE_CONNECTION_TIME = 60
DISCOVERY_CANDIDATE_TTL = 120
MAX_DISCOVERY_CANDIDATES = 8
_RECOVERABLE_CLEANUP_ERRORS = (ClientError, HomeConnectError, OSError, RuntimeError)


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
        self._host = config_entry.data[CONF_HOST]
        self._discovered_hosts: tuple[str, ...] = ()
        self._discovery_expires = 0.0

    def consider_discovery(self, addresses: Sequence[IPv4Address | IPv6Address]) -> str:
        """Remember advertised fallbacks without touching the live session."""
        hosts = self._candidate_hosts(addresses)
        if not hosts:
            return (
                "unchanged"
                if any(str(address) == self._host for address in addresses)
                else ("no_usable_alternate")
            )
        already_cached = hosts == self._discovered_hosts
        self._discovered_hosts = hosts
        self._discovery_expires = self.hass.loop.time() + DISCOVERY_CANDIDATE_TTL
        return "alternate_already_cached" if already_cached else "alternate_cached"

    def _candidate_hosts(self, addresses: Iterable[IPv4Address | IPv6Address]) -> tuple[str, ...]:
        """Filter and cap address candidates in a deterministic order."""
        try:
            current = ip_address(self._host)
        except ValueError:
            current = None
        candidates = {
            str(address)
            for address in addresses
            if address != current
            and not address.is_unspecified
            and not address.is_multicast
            and (address.version == 4 or not address.is_link_local or address.scope_id)
        }
        return tuple(sorted(candidates)[:MAX_DISCOVERY_CANDIDATES])

    def _recovery_hosts(self) -> tuple[str, ...]:
        """Use recent announcements or the passive cache after a primary failure."""
        entry = self.config_entry
        if entry.data.get(CONF_MANUAL_HOST, False):
            return ()
        if self.hass.loop.time() >= self._discovery_expires:
            self._discovered_hosts = ()
        if self._discovered_hosts or not entry.unique_id:
            return self._discovered_hosts
        return self._candidate_hosts(
            address
            for addresses in cached_appliance_addresses(self.hass, entry.unique_id)
            for address in addresses
        )

    def start(self) -> None:
        """Start the worker once, without blocking Home Assistant setup."""
        if self._worker is None and not self._closed:
            self._worker = self.config_entry.async_create_background_task(
                self.hass, self._connect(), "homeconnect_local_auto connection"
            )
            self._worker.add_done_callback(self._worker_done)

    def _worker_done(self, task: asyncio.Task) -> None:
        """Expose a worker crash using a sanitized reason."""
        if task.cancelled():
            return
        error = task.exception()
        self.lifecycle.unexpected_worker_exits += 1
        self.lifecycle.event("worker_stopped")
        self.last_failure = "worker_stopped"
        self.logger.error(
            "Local appliance connection worker stopped (%s)",
            _failure_name(error) if isinstance(error, Exception) else "unexpected_exit",
        )

    async def close(self, reason: str = "intentional_unload") -> None:
        """Cancel the entry's worker before disposing of the socket."""
        async with self._close_lock:
            if self._closed:
                return
            self.lifecycle.last_disconnect_reason = reason
            self.lifecycle.event(reason)
            try:
                if self._worker is not None:
                    self._worker.cancel()
                    await asyncio.gather(self._worker, return_exceptions=True)
            finally:
                try:
                    await self.appliance.close()
                except _RECOVERABLE_CLEANUP_ERRORS as err:
                    self._record_cleanup_failure(err)
                finally:
                    self.last_failure = None
                    self._closed = True

    def _set_connected(self, *, connected: bool) -> None:
        if self.connected != connected:
            self.connected = connected
            self.async_set_updated_data(None)

    def _record_initialized_connection(self, host: str) -> None:
        """Adopt a successfully initialized endpoint and publish availability."""
        if host != self._host:
            self._host = host
            self._discovered_hosts = tuple(
                candidate for candidate in self._discovered_hosts if candidate != host
            )
            entry = self.config_entry
            manual_host = entry.data.get(CONF_MANUAL_HOST, False)
            if not manual_host and self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_HOST: host}
            ):
                self.lifecycle.address_recovered()
        self.lifecycle.successful_connections += 1
        self.last_failure = None
        self.lifecycle.event("reconnected" if self._attempts > 1 else "connected")
        self.last_initialized = self.hass.loop.time()
        self._set_connected(connected=True)

    def _record_attempt_failure(self, *, initialized: bool) -> None:
        """Distinguish transport loss from a failed initialization."""
        if initialized:
            self.lifecycle.unexpected_disconnects += 1
            self.lifecycle.event("transport_disconnect")
        else:
            self.lifecycle.initialization_failures += 1
            self.lifecycle.event("initialization_failure")
        self.lifecycle.last_disconnect_reason = self.last_failure
        self.lifecycle.last_connection_failure = self.last_failure

    def _record_cleanup_failure(self, error: Exception) -> None:
        reason = _failure_name(error)
        self.lifecycle.cleanup_failures += 1
        self.lifecycle.last_cleanup_failure = reason
        self.logger.warning("Local appliance connection cleanup failed (%s)", reason)

    async def _cleanup_attempt(self) -> None:
        try:
            self._set_connected(connected=False)
        finally:
            try:
                await self.appliance.disconnect()
            except _RECOVERABLE_CLEANUP_ERRORS as err:
                self._record_cleanup_failure(err)

    async def _wait_before_retry(self, now: float, retry_delay: float) -> None:
        """Publish the retry deadline and clear it even if the worker is cancelled."""
        self.retry_count += 1
        delay = uniform(retry_delay * 0.8, retry_delay)  # noqa: S311
        self.next_retry = now + delay
        try:
            await sleep(delay)
        finally:
            self.next_retry = None

    async def _connect(self) -> None:
        retry_delay = INITIAL_RETRY_DELAY
        last_warning = float("-inf")
        session_host = self._host
        current_host_failed = False
        alternate_index = 0
        while True:
            initialized = False
            # First retry the last working endpoint. A failed initialization lets
            # the next scheduled attempt try discovery, without resetting backoff.
            host = self._host
            if current_host_failed and (alternates := self._recovery_hosts()):
                host = alternates[alternate_index % len(alternates)]
                alternate_index += 1
            try:
                if host != session_host:
                    self.appliance.set_disconnected_host(host)
                    session_host = host
                if self._attempts:
                    self.lifecycle.reconnect_attempts += 1
                    self.lifecycle.event("reconnect_attempt")
                self._attempts += 1
                await self.appliance.connect()
                if not self.appliance.connected:
                    self.last_failure = "disconnected_during_initialization"
                else:
                    initialized = True
                    self._record_initialized_connection(host)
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
                await self._cleanup_attempt()

            current_host_failed = not initialized and host == self._host
            self._record_attempt_failure(initialized=initialized)
            now = self.hass.loop.time()
            if now - last_warning >= MAX_RETRY_DELAY:
                self.logger.warning(
                    "Local appliance connection interrupted (%s)", self.last_failure
                )
                last_warning = now
            await self._wait_before_retry(now, retry_delay)
            retry_delay = min(retry_delay * 2, MAX_RETRY_DELAY)
