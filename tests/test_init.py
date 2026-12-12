"""Tests for integration init."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, Mock

import pytest
from custom_components import homeconnect_local_auto
from custom_components.homeconnect_local_auto.observability import lifecycle
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeconnect_websocket.testutils import MockAppliance
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .const import CONFIG_ENTRIES, DEVICE_DESCRIPTION, DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


@pytest.mark.parametrize(("config_entry"), CONFIG_ENTRIES)
async def test_load_unload_entry(
    config_entry: MockConfigEntry,
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test setup and unload config entry."""
    appliance = MockAppliance(DEVICE_DESCRIPTION, "host", "mock_app", "mock_app_id", "PSK_KEY")
    appliance.connected = False
    appliance.disconnect = AsyncMock()
    appliance_mock = Mock(return_value=appliance)
    monkeypatch.setattr(homeconnect_local_auto.coordinator, "HomeAppliance", appliance_mock)

    load_description_mock = Mock(return_value=DEVICE_DESCRIPTION)
    monkeypatch.setattr(homeconnect_local_auto, "load_description", load_description_mock)

    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.LOADED
    health = lifecycle(hass, config_entry.entry_id)
    assert health.setup_attempts == 1

    appliance_mock.assert_called_once_with(
        description=DEVICE_DESCRIPTION,
        host="1.2.3.4",
        app_name="Homeassistant",
        app_id="Test_Device_ID",
        psk64="PSK_KEY",
        iv64="AES_IV",
    )

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.NOT_LOADED
    assert health.successful_unloads == 1
    assert health.last_disconnect_reason == "intentional_unload"

    appliance.session.close.assert_awaited_once()


@pytest.mark.parametrize(("config_entry"), CONFIG_ENTRIES)
async def test_remove_entry(
    config_entry: MockConfigEntry,
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test remove config entry."""
    unlink_mock = Mock()
    rmdir_mock = Mock()
    monkeypatch.setattr(Path, "unlink", unlink_mock)
    monkeypatch.setattr(Path, "rmdir", rmdir_mock)

    config_entry.add_to_hass(hass)

    assert await hass.config_entries.async_remove(config_entry.entry_id)
    if config_entry.version == 2:
        assert unlink_mock.call_count == 2
        rmdir_mock.assert_called_once()
    if config_entry.version == 1:
        unlink_mock.assert_not_called()
        rmdir_mock.assert_not_called()


async def test_disable_and_enable_replaces_owned_worker(
    hass: HomeAssistant, mock_appliance: MockAppliance
) -> None:
    """Disable cancels the existing worker. Enable starts one new worker."""
    entry = MockConfigEntry(
        domain=DOMAIN, version=1, unique_id="synthetic", data=CONFIG_ENTRIES[0].data
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    initial_worker = entry.runtime_data.coordinator._worker

    assert await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    assert initial_worker.cancelled()
    assert entry.state is ConfigEntryState.NOT_LOADED

    assert await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
    worker = entry.runtime_data.coordinator._worker
    assert worker is not initial_worker
    assert not worker.done()
    health = lifecycle(hass, entry.entry_id)
    assert health.setup_attempts == 2
    assert health.successful_unloads == 1

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert worker.cancelled()


async def test_profile_setup_failure_is_recorded(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failure before coordinator creation also leaves sanitized evidence."""
    entry = MockConfigEntry(domain=DOMAIN, version=2, data=CONFIG_ENTRIES[1].data)
    monkeypatch.setattr(
        homeconnect_local_auto, "load_description", Mock(side_effect=ValueError("synthetic-secret"))
    )
    with pytest.raises(ValueError, match="synthetic-secret"):
        await homeconnect_local_auto.async_setup_entry(hass, entry)
    health = lifecycle(hass, entry.entry_id)
    assert health.setup_failures == 1
    assert health.last_event == "setup_failure"
    assert "synthetic-secret" not in str(health.snapshot())
