"""Ensure connection diagnostics only contain explicitly selected metadata."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from custom_components.homeconnect_local_auto.const import CONF_PSK, DOMAIN
from custom_components.homeconnect_local_auto.diagnostics import async_get_config_entry_diagnostics
from custom_components.homeconnect_local_auto.observability import forget_lifecycle, lifecycle
from pytest_homeassistant_custom_component.common import MockConfigEntry

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


async def test_diagnostics_excludes_config_and_appliance_data(hass: HomeAssistant) -> None:
    """Credentials and arbitrary future fields must never be serialized."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_PSK: "synthetic-psk", "future_token": "synthetic-token"},
    )
    now = hass.loop.time()
    lifecycle(hass, entry.entry_id).last_connection_failure = "connection_refused"
    entry.runtime_data = SimpleNamespace(
        appliance=SimpleNamespace(info={"serialNumber": "synthetic-serial"}),
        coordinator=SimpleNamespace(
            connected=False,
            last_failure="timeout",
            last_initialized=now - 20,
            retry_count=2,
            next_retry=now + 5,
        ),
    )
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["connection"]["current_failure"] == "timeout"
    assert result["connection"]["last_failure"] == "connection_refused"
    assert result["connection"]["retries_since_stable_connection"] == 2
    assert result["connection"]["connection_uptime_seconds"] is None
    assert result["lifecycle"]["successful_connections"] == 0
    assert entry.entry_id not in json.dumps(result)
    assert "synthetic-" not in json.dumps(result)

    entry.runtime_data.coordinator.connected = True
    entry.runtime_data.coordinator.last_failure = None
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["connection"]["current_failure"] is None
    assert result["connection"]["last_failure"] == "connection_refused"


async def test_lifecycle_record_retention_and_removal(hass: HomeAssistant) -> None:
    """Reloads reuse one record; removal releases it; addresses stay absent."""
    health = lifecycle(hass, "synthetic-entry")
    health.discovery(
        stored_host="192.0.2.1",
        advertised_host="2001:db8::1",
        advertised_hosts=["192.0.2.1", "2001:db8::1"],
        decision="alternate_cached",
        connected=True,
    )
    health.address_recovered()
    changed_at = health.last_address_change_at
    health.discovery(
        stored_host="2001:db8::1",
        advertised_host="2001:db8::1",
        advertised_hosts=["2001:db8::1"],
        decision="unchanged",
        connected=None,
    )
    assert lifecycle(hass, "synthetic-entry") is health
    assert health.discovery_reload_requests == 0
    assert health.discovery_address_changes == 1
    assert health.last_address_change_at == changed_at
    assert health.last_reload_requested_while_connected is None
    assert "192.0.2" not in json.dumps(health.snapshot())
    assert "2001:db8" not in json.dumps(health.snapshot())
    forget_lifecycle(hass, "synthetic-entry")
    assert lifecycle(hass, "synthetic-entry").discovery_announcements == 0
