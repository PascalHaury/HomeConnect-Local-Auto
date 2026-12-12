"""Bounded, address-free lifecycle evidence retained across entry reloads."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from ipaddress import ip_address
from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


@dataclass
class Lifecycle:
    """Counters since HA start (or entry removal); never persisted to disk."""

    setup_attempts: int = 0
    setup_failures: int = 0
    unload_attempts: int = 0
    successful_unloads: int = 0
    successful_connections: int = 0
    unexpected_disconnects: int = 0
    reconnect_attempts: int = 0
    initialization_failures: int = 0
    cleanup_failures: int = 0
    unexpected_worker_exits: int = 0
    discovery_announcements: int = 0
    discovery_address_changes: int = 0
    discovery_reload_requests: int = 0
    last_event: str | None = None
    last_event_at: str | None = None
    last_setup_at: str | None = None
    last_unload_at: str | None = None
    last_disconnect_reason: str | None = None
    last_connection_failure: str | None = None
    last_cleanup_failure: str | None = None
    last_recovered_at: str | None = None
    last_discovery_decision: str | None = None
    last_discovery_at: str | None = None
    last_discovery_connected: bool | None = None
    last_discovery_address_family_changed: bool | None = None
    last_discovery_contains_stored_address: bool | None = None
    last_reload_requested_at: str | None = None
    last_reload_requested_while_connected: bool | None = None
    last_address_change_at: str | None = None

    def event(self, reason: str) -> None:
        """Record an integration-controlled label, never exception or device data."""
        self.last_event = reason
        self.last_event_at = dt_util.utcnow().isoformat()
        if reason == "setup_started":
            self.last_setup_at = self.last_event_at
        elif reason == "unload_started":
            self.last_unload_at = self.last_event_at
        elif reason == "reconnected":
            self.last_recovered_at = self.last_event_at

    def snapshot(self) -> dict:
        """Export only these fixed fields, never the entry ID used internally."""
        return asdict(self)

    def discovery(
        self,
        *,
        stored_host: str,
        advertised_host: str,
        advertised_hosts: list[str],
        decision: str,
        connected: bool | None,
    ) -> None:
        """Record the existing flow's decision without retaining any endpoint."""
        self.discovery_announcements += 1
        self.last_discovery_at = dt_util.utcnow().isoformat()
        self.last_discovery_connected = connected
        self.last_discovery_contains_stored_address = stored_host in advertised_hosts
        try:
            self.last_discovery_address_family_changed = (
                ip_address(stored_host).version != ip_address(advertised_host).version
            )
        except ValueError:
            self.last_discovery_address_family_changed = None
        self.last_discovery_decision = decision
        if decision == "setup_retry_reload_requested":
            self.discovery_reload_requests += 1
            self.last_reload_requested_at = self.last_discovery_at
            self.last_reload_requested_while_connected = connected

    def address_recovered(self) -> None:
        """Record a replacement only after successful protocol initialization."""
        self.discovery_address_changes += 1
        self.last_address_change_at = dt_util.utcnow().isoformat()


_KEY: HassKey[dict[str, Lifecycle]] = HassKey("homeconnect_local_auto_lifecycle")


def lifecycle(hass: HomeAssistant, entry_id: str) -> Lifecycle:
    """Keep one fixed-size record per entry, including while it is unloaded."""
    return hass.data.setdefault(_KEY, {}).setdefault(entry_id, Lifecycle())


def forget_lifecycle(hass: HomeAssistant, entry_id: str) -> None:
    """Release the record when its config entry is removed."""
    hass.data.get(_KEY, {}).pop(entry_id, None)
