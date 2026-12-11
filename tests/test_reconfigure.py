"""Verify local address changes preserve the appliance configuration."""

from __future__ import annotations

from typing import TYPE_CHECKING

from custom_components.homeconnect_local_auto.const import CONF_MANUAL_HOST, DOMAIN
from homeassistant.config_entries import SOURCE_RECONFIGURE
from homeassistant.const import CONF_HOST
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .const import MOCK_AES_DEVICE_ID, MOCK_CONFIG_DATA_2

if TYPE_CHECKING:
    from unittest.mock import AsyncMock

    from homeassistant.core import HomeAssistant


async def test_reconfigure_changes_only_host(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """Reject URLs and allow editing the address while an appliance is offline."""
    entry = MockConfigEntry(
        domain=DOMAIN, version=2, data=MOCK_CONFIG_DATA_2, unique_id=MOCK_AES_DEVICE_ID
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"entry_id": entry.entry_id, "source": SOURCE_RECONFIGURE}
    )
    assert result["step_id"] == "reconfigure"

    rejected = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "https://example.invalid:8000/path"}
    )
    assert rejected["type"] is FlowResultType.FORM
    assert rejected["errors"] == {CONF_HOST: "invalid_host"}
    assert entry.data == MOCK_CONFIG_DATA_2

    updated = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.9"}
    )
    await hass.async_block_till_done()
    assert updated["reason"] == "reconfigure_successful"
    assert entry.data == {
        **MOCK_CONFIG_DATA_2,
        CONF_HOST: "192.0.2.9",
        CONF_MANUAL_HOST: True,
    }
    assert entry.unique_id == MOCK_AES_DEVICE_ID
    mock_setup_entry.assert_awaited_once()
