"""Test for config flow zeroconf discovery."""

from __future__ import annotations

from dataclasses import replace
from ipaddress import ip_address
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import ANY, Mock, patch
from uuid import uuid4

from custom_components.homeconnect_local_auto import config_flow, coordinator
from custom_components.homeconnect_local_auto.observability import lifecycle
from custom_components.homeconnect_local_auto.const import (
    CONF_AES_IV,
    CONF_APPLIANCE_INFO,
    CONF_DESCRIPTION_FILENAME,
    CONF_FEATURE_FILENAME,
    CONF_FILE,
    CONF_MANUAL_HOST,
    CONF_PSK,
    DOMAIN,
)
from homeassistant.config_entries import SOURCE_ZEROCONF
from homeassistant.const import CONF_DESCRIPTION, CONF_DEVICE_ID, CONF_HOST, CONF_NAME
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry

from . import MockAppliance
from .const import DEVICE_DESCRIPTION
from .const import MOCK_CONFIG_DATA_1 as MOCK_CONFIG_DATA
from .const import MOCK_TLS_DEVICE_ID, MOCK_TLS_DEVICE_INFO

if TYPE_CHECKING:
    from unittest.mock import AsyncMock, MagicMock

    import pytest
    from homeassistant.core import HomeAssistant

MOCK_ZEROCONF_DATA = ZeroconfServiceInfo(
    ip_address=ip_address("127.0.0.2"),
    ip_addresses=[ip_address("127.0.0.2")],
    hostname=f"test_brand-test_tls-{MOCK_TLS_DEVICE_ID}.local.",
    name="Test_TLS Test_Brand Test_vib._homeconnect._tcp.local.",
    port=443,
    properties={
        "txtvers": "2",
        "vers": "5.4-3.11.4.1",
        "id": MOCK_TLS_DEVICE_ID,
        "mac": "000000000001",
        "brand": "Test_Brand",
        "type": "Test_TLS",
        "vib": "Test_vib",
        "info": None,
        "tls": "true",
    },
    type="_homeconnect._tcp.local.",
)

UPLOADED_FILE = str(uuid4())


async def test_zeroconf_init(
    hass: HomeAssistant,
    mock_process_profile_file: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    mock_setup_entry: AsyncMock,
    mock_write_file: MagicMock,
    mock_parse_device_description: Mock,
) -> None:
    """Test setup from zeroconf discovery."""
    # The original entry must not suppress manual ZIP selection in our discovery flow.
    original = MockConfigEntry(
        domain="homeconnect_ws", data={CONF_HOST: "192.0.2.1"}, unique_id=MOCK_TLS_DEVICE_ID
    )
    original.add_to_hass(hass)
    appliance = MockAppliance(MOCK_TLS_DEVICE_INFO)
    monkeypatch.setattr(config_flow, "HomeAppliance", appliance)

    randbytes = Mock()
    randbytes.return_value = bytes.fromhex("01020304")
    monkeypatch.setattr(config_flow.random, "randbytes", randbytes)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=MOCK_ZEROCONF_DATA
    )
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "upload"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "upload"
    assert not result["errors"]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_FILE: UPLOADED_FILE,
        },
    )
    assert appliance.description == mock_parse_device_description.return_value
    assert appliance.host == "127.0.0.2"
    assert appliance.app_name == "Homeassistant"
    assert appliance.app_id == "01020304"
    assert appliance.psk64 == MOCK_TLS_DEVICE_INFO["key"]
    assert appliance.iv64 is None

    appliance._connect.assert_awaited_once()
    appliance._close.assert_awaited_once()
    mock_parse_device_description.assert_called_once_with(
        b"TLS_DeviceDescription",
        b"TLS_FeatureMapping",
    )
    mock_process_profile_file.assert_called_once_with(ANY, UPLOADED_FILE)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Test_Brand Test_TLS"
    assert result["data"][CONF_DESCRIPTION_FILENAME] == "01020304/DeviceDescription.xml"
    assert result["data"][CONF_FEATURE_FILENAME] == "01020304/FeatureMapping.xml"
    assert result["data"][CONF_HOST] == "127.0.0.2"
    assert result["data"][CONF_PSK] == MOCK_TLS_DEVICE_INFO["key"]
    assert CONF_AES_IV not in result["data"]
    assert result["data"][CONF_NAME] == "Test_Brand Test_TLS"
    assert result["data"][CONF_DEVICE_ID] == "01020304"
    assert result["data"][CONF_APPLIANCE_INFO] == {
        field: MOCK_TLS_DEVICE_INFO[field]
        for field in ("brand", "type", "vib", "deviceID", "mac")
        if field in MOCK_TLS_DEVICE_INFO
    }

    mock_write_file.assert_any_call(
        ANY,
        "01020304/DeviceDescription.xml",
        b"TLS_DeviceDescription",
    )

    mock_write_file.assert_any_call(
        ANY,
        "01020304/FeatureMapping.xml",
        b"TLS_FeatureMapping",
    )
    mock_setup_entry.assert_awaited_once()
    assert mock_setup_entry.call_args.args[1].domain == DOMAIN
    assert original.data[CONF_HOST] == "192.0.2.1"
    assert all(
        call.args[0] == Path(hass.config.path(".storage", DOMAIN))
        for call in mock_write_file.call_args_list
    )


async def test_zeroconf_duplicate_entry(
    hass: HomeAssistant,
    mock_setup_entry: AsyncMock,
) -> None:
    """Test zeroconf discovered duplicate entry."""
    mock_config = MockConfigEntry(
        domain=DOMAIN,
        data=MOCK_CONFIG_DATA,
        unique_id=MOCK_TLS_DEVICE_ID,
    )
    mock_config.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=MOCK_ZEROCONF_DATA
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    mock_setup_entry.assert_not_awaited()


async def test_zeroconf_unloaded_entry_does_not_update_host(
    hass: HomeAssistant,
    mock_setup_entry: AsyncMock,
) -> None:
    """Without a worker to check the candidate, discovery leaves the host alone."""
    mock_config = MockConfigEntry(
        domain=DOMAIN,
        data=MOCK_CONFIG_DATA,
        unique_id=MOCK_TLS_DEVICE_ID,
    )
    mock_config.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=MOCK_ZEROCONF_DATA
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert mock_config.data[CONF_HOST] == MOCK_CONFIG_DATA[CONF_HOST]
    mock_setup_entry.assert_not_awaited()


async def test_zeroconf_update_manual_host(
    hass: HomeAssistant,
    mock_setup_entry: AsyncMock,
) -> None:
    """Test updating host from zeroconf discovery when manual host is set."""
    mock_config = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_DESCRIPTION: "description",
            CONF_HOST: "1.2.3.4",
            CONF_PSK: "PSK_KEY",
            CONF_AES_IV: "AES_IV",
            CONF_DEVICE_ID: "Test_Device_ID",
            CONF_NAME: "Fake_Brand HomeAppliance",
            CONF_MANUAL_HOST: True,
        },
        unique_id=MOCK_TLS_DEVICE_ID,
    )
    mock_config.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=MOCK_ZEROCONF_DATA
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert mock_config.data[CONF_HOST] == "1.2.3.4"
    health = lifecycle(hass, mock_config.entry_id)
    assert health.last_discovery_decision == "manual_host_preserved"
    assert health.discovery_address_changes == 0
    mock_setup_entry.assert_not_awaited()


async def test_zeroconf_invalid_discovery_info(
    hass: HomeAssistant,
    mock_setup_entry: AsyncMock,
) -> None:
    """Test zeroconf with invalid_discovery_info."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_ZEROCONF},
        data=ZeroconfServiceInfo(
            ip_address=ip_address("127.0.0.2"),
            ip_addresses=[ip_address("127.0.0.2")],
            hostname=f"test_brand-test_tls-{MOCK_TLS_DEVICE_ID}.local.",
            name="Test_TLS Test_Brand Test_vib._homeconnect._tcp.local.",
            port=443,
            properties={},
            type="_homeconnect._tcp.local.",
        ),
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "invalid_discovery_info"
    mock_setup_entry.assert_not_awaited()


async def test_discovery_keeps_healthy_connection(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, mock_appliance: Mock
) -> None:
    """Alternating primary addresses leave the loaded entry and session intact."""
    entry = MockConfigEntry(domain=DOMAIN, data=MOCK_CONFIG_DATA, unique_id=MOCK_TLS_DEVICE_ID)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    worker = coordinator.HomeConnectCoordinator(hass, entry, DEVICE_DESCRIPTION)
    worker.connected = True
    entry.runtime_data = SimpleNamespace(coordinator=worker)
    modified_at = entry.modified_at
    current = ip_address(MOCK_CONFIG_DATA[CONF_HOST])
    discovery = replace(
        MOCK_ZEROCONF_DATA,
        ip_address=ip_address("2001:db8::2"),
        ip_addresses=[current, ip_address("2001:db8::2")],
    )
    with patch.object(hass.config_entries, "async_reload", return_value=True) as reload_entry:
        for announcement in (replace(discovery, ip_address=current), discovery) * 3:
            await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": SOURCE_ZEROCONF}, data=announcement
            )
        await hass.async_block_till_done()
        reload_entry.assert_not_awaited()
    assert entry.modified_at == modified_at
    assert entry.data[CONF_HOST] == str(current)
    assert worker.connected
    mock_appliance.disconnect.assert_not_awaited()
    health = lifecycle(hass, entry.entry_id)
    assert health.discovery_reload_requests == 0
    assert health.discovery_address_changes == 0
    assert health.last_discovery_decision == "alternate_already_cached"
    assert health.last_discovery_connected is True
    assert health.last_discovery_address_family_changed is True
    assert health.last_discovery_contains_stored_address is True
    assert "2001:db8" not in str(health.snapshot())
    mock_setup_entry.assert_awaited_once()


async def test_unchanged_discovery_does_not_record_address_update(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """Repeated identical announcements do not increment address changes/reloads."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={**MOCK_CONFIG_DATA, CONF_HOST: str(MOCK_ZEROCONF_DATA.ip_address)},
        unique_id=MOCK_TLS_DEVICE_ID,
    )
    entry.add_to_hass(hass)
    with patch.object(hass.config_entries, "async_reload", return_value=True) as reload_entry:
        for _ in range(3):
            await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": SOURCE_ZEROCONF}, data=MOCK_ZEROCONF_DATA
            )
        await hass.async_block_till_done()
        reload_entry.assert_not_awaited()
    health = lifecycle(hass, entry.entry_id)
    assert health.discovery_announcements == 3
    assert health.discovery_address_changes == 0
    assert health.last_discovery_decision == "unchanged"
    mock_setup_entry.assert_not_awaited()
