"""Ensure connection diagnostics only contain explicitly selected metadata."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from custom_components.homeconnect_local_auto.const import CONF_PSK, DOMAIN
from custom_components.homeconnect_local_auto.diagnostics import async_get_config_entry_diagnostics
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
    assert result["connection"]["last_failure"] == "timeout"
    assert result["connection"]["retries_since_stable_connection"] == 2
    assert "synthetic-" not in json.dumps(result)
