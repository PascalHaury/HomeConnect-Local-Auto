"""Report local connection diagnostics without exporting appliance data."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.loader import async_get_integration

from .const import DOMAIN
from .observability import lifecycle

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from . import HCConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: HCConfigEntry
) -> dict[str, Any]:
    """Return only connection health and version metadata."""
    integration = await async_get_integration(hass, DOMAIN)
    coordinator = entry.runtime_data.coordinator
    now = hass.loop.time()
    initialized = coordinator.last_initialized
    next_retry = coordinator.next_retry
    health = lifecycle(hass, entry.entry_id)
    return {
        "integration_version": integration.version,
        "requirements": integration.requirements,
        "config_entry_version": entry.version,
        "lifecycle_counter_lifetime": "since_ha_start_or_entry_removal_including_reloads",
        "lifecycle": health.snapshot(),
        "connection": {
            "connected": coordinator.connected,
            "connection_uptime_seconds": (
                round(now - initialized, 1)
                if coordinator.connected and initialized is not None
                else None
            ),
            "current_failure": coordinator.last_failure,
            "last_failure": health.last_connection_failure,
            "seconds_since_initialization": (
                round(now - initialized, 1) if initialized is not None else None
            ),
            "retries_since_stable_connection": coordinator.retry_count,
            "seconds_until_retry": (
                round(max(0, next_retry - now), 1) if next_retry is not None else None
            ),
        },
    }
