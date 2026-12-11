"""Regression coverage for credentials refreshed from an uploaded profile."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import uuid4

from custom_components.homeconnect_local_auto import config_flow
from custom_components.homeconnect_local_auto.const import (
    CONF_DESCRIPTION_FILENAME,
    CONF_FEATURE_FILENAME,
    CONF_FILE,
    CONF_PSK,
    DOMAIN,
)
from homeassistant.const import CONF_DEVICE_ID
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from . import MockAppliance
from .const import MOCK_AES_DEVICE_ID, MOCK_AES_DEVICE_INFO, MOCK_CONFIG_DATA_2

if TYPE_CHECKING:
    from unittest.mock import AsyncMock, MagicMock, Mock

    import pytest
    from homeassistant.core import HomeAssistant


async def test_reauth_preserves_stored_profile_paths(
    hass: HomeAssistant,
    mock_process_profile_file: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    mock_setup_entry: AsyncMock,
    mock_parse_device_description: Mock,
) -> None:
    """A version 2 credential refresh must still reference the installed files."""
    monkeypatch.setattr(config_flow, "HomeAppliance", MockAppliance(MOCK_AES_DEVICE_INFO))
    mock_process_profile_file.return_value[MOCK_AES_DEVICE_ID]["info"]["key"] = "New_AES_PSK_KEY"
    entry = MockConfigEntry(
        domain=DOMAIN, version=2, data=MOCK_CONFIG_DATA_2, unique_id=MOCK_AES_DEVICE_ID
    )
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "upload"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={CONF_FILE: str(uuid4())}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PSK] == "New_AES_PSK_KEY"
    for field in (CONF_DEVICE_ID, CONF_DESCRIPTION_FILENAME, CONF_FEATURE_FILENAME):
        assert entry.data[field] == MOCK_CONFIG_DATA_2[field]
    mock_setup_entry.assert_awaited_once()
