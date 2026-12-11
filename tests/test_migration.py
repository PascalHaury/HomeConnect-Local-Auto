"""Exercise inherited storage layouts without recreating registry entries."""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from custom_components import homeconnect_local_auto
from custom_components.homeconnect_local_auto.const import DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .const import CONFIG_ENTRIES, DEVICE_DESCRIPTION

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


@pytest.mark.parametrize("old_entry", CONFIG_ENTRIES)
async def test_existing_registry_survives_setup_reload(
    hass: HomeAssistant,
    old_entry: MockConfigEntry,
    mock_appliance: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Load both original schemas and preserve a user-disabled diagnostic entity."""
    data = deepcopy(dict(old_entry.data))
    entry = MockConfigEntry(
        domain=DOMAIN, version=old_entry.version, unique_id=old_entry.unique_id, data=data
    )
    entry.add_to_hass(hass)
    monkeypatch.setattr(
        homeconnect_local_auto, "load_description", Mock(return_value=DEVICE_DESCRIPTION)
    )

    device_registry = dr.async_get(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.unique_id)},
    )
    device_registry.async_update_device(device.id, name_by_user="Existing appliance")
    registry = er.async_get(hass)
    unique_id = f"{DEVICE_DESCRIPTION['info']['deviceID']}-connection"
    entity = registry.async_get_or_create(
        "binary_sensor",
        DOMAIN,
        unique_id,
        suggested_object_id="existing_connection",
        disabled_by=er.RegistryEntryDisabler.USER,
        device_id=device.id,
        config_entry=entry,
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.version == old_entry.version
    assert entry.data == data
    retained = registry.async_get(entity.entity_id)
    assert retained.unique_id == unique_id
    assert retained.disabled_by is er.RegistryEntryDisabler.USER
    assert retained.device_id == device.id
    assert device_registry.async_get(device.id).name_by_user == "Existing appliance"
    assert hass.states.get(entity.entity_id) is None


async def test_unknown_config_version_is_not_migrated(hass: HomeAssistant) -> None:
    """Refuse an unknown future schema without touching data."""
    entry = MockConfigEntry(domain=DOMAIN, version=3, data={"future": True})
    assert not await homeconnect_local_auto.async_migrate_entry(hass, entry)
    assert dict(entry.data) == {"future": True}
