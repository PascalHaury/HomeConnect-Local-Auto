"""Exercise parallel domains with a synthetic original integration, without hardware."""

from __future__ import annotations

import ast
import json
import logging
import re
import tomllib
from copy import deepcopy
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml
from custom_components import homeconnect_local_auto as integration
from custom_components.homeconnect_local_auto import config_flow
from custom_components.homeconnect_local_auto.connection import LocalAppliance, LocalSession
from custom_components.homeconnect_local_auto.const import (
    CONF_DESCRIPTION_FILENAME,
    CONF_FEATURE_FILENAME,
    DOMAIN,
)
from custom_components.homeconnect_local_auto.discovery import HOME_CONNECT_SERVICE
from custom_components.homeconnect_local_auto.storage import profile_path
from homeassistant.components.zeroconf.discovery import ZeroconfDiscovery
from homeassistant.config_entries import (
    HANDLERS,
    SOURCE_ZEROCONF,
    ConfigEntryDisabler,
    ConfigEntryState,
    ConfigFlow,
)
from homeassistant.const import ATTR_DEVICE_ID, CONF_HOST
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeconnect_websocket import HomeAppliance
from homeconnect_websocket.session import HCSessionReconnect
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    mock_integration,
    mock_platform,
)

from .const import DEVICE_DESCRIPTION, MOCK_CONFIG_DATA_2, MOCK_TLS_DEVICE_ID
from .test_zeroconf import MOCK_ZEROCONF_DATA

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

# Explicit original-domain references are isolation sentinels, never migration inputs.
ORIGINAL_DOMAIN = "homeconnect_ws"
COMPONENTS = Path(__file__).resolve().parents[1] / "custom_components"


def test_manifest_key_order() -> None:
    """Follow Hassfest's domain/name-first, alphabetical manifest convention."""
    manifest = json.loads((COMPONENTS / DOMAIN / "manifest.json").read_text(encoding="utf-8"))
    assert list(manifest) == ["domain", "name", *sorted(manifest.keys() - {"domain", "name"})]
    assert manifest["categories"] == ["appliances_cleaning"]


def test_client_identity_is_self_contained() -> None:
    """The installed source includes one literal application ID and no private module."""
    package = COMPONENTS / DOMAIN
    constants = ast.parse((package / "const.py").read_text(encoding="utf-8"))
    assignments = [
        node
        for node in constants.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "PROJECT_CLIENT_ID"
    ]
    assert len(assignments) == 1
    value = assignments[0].value
    assert isinstance(value, ast.Constant)
    assert isinstance(value.value, str)
    assert len(value.value) > 20
    authentication = ast.parse((package / "auth.py").read_text(encoding="utf-8"))
    assert any(
        isinstance(node, ast.ImportFrom)
        and node.module == "const"
        and any(alias.name == "PROJECT_CLIENT_ID" for alias in node.names)
        for node in authentication.body
    )
    assert not (package / "_project_client.py").exists()
    assert not (package / "application_credentials.py").exists()
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    assert "application_credentials" not in manifest.get("dependencies", [])


@pytest.mark.parametrize(
    "document",
    ["README.md", "docs/migration.md"],
)
def test_repository_installation_redirects(document: str) -> None:
    """Marketplace and legacy HACS can add a previously unregistered repository."""
    text = (COMPONENTS.parent / document).read_text(encoding="utf-8")
    urls = re.findall(
        r"https://my\.home-assistant\.io/redirect/(?:marketplace|hacs)_repository/\?[^)\s]+", text
    )
    paths = set()
    for url in urls:
        parts = urlsplit(url)
        paths.add(parts.path)
        assert parse_qs(parts.query) == {
            "owner": ["PascalHaury"],
            "repository": ["HomeConnect-Local-Auto"],
            "category": ["integration"],
        }
    assert paths == {"/redirect/marketplace_repository/", "/redirect/hacs_repository/"}


def test_installation_identity_and_shared_requirement() -> None:
    """HACS installs one matching directory; requirements match the reviewed original."""
    package = COMPONENTS / DOMAIN
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    hacs = json.loads((COMPONENTS.parent / "hacs.json").read_text(encoding="utf-8"))
    reference = json.loads(
        (Path(__file__).parent / "fixtures/original_manifest_reference.json").read_text(
            encoding="utf-8"
        )
    )
    assert DOMAIN == manifest["domain"] == package.name == "homeconnect_local_auto"
    assert manifest["name"] == hacs["name"] == "HomeConnect-Local-Auto"
    project = tomllib.loads((COMPONENTS.parent / "pyproject.toml").read_text(encoding="utf-8"))
    assert manifest["version"] == project["project"]["version"]
    assert [path.name for path in COMPONENTS.iterdir() if (path / "manifest.json").exists()] == [
        DOMAIN
    ]
    assert not (COMPONENTS / ORIGINAL_DOMAIN).exists()
    assert (
        manifest["requirements"]
        == reference["requirements"]
        == [f"homeconnect-websocket=={version('homeconnect-websocket')}"]
    )
    assert manifest["zeroconf"] == reference["zeroconf"] == [HOME_CONNECT_SERVICE]
    assert manifest["loggers"] == [f"custom_components.{DOMAIN}"]
    assert manifest["documentation"] == "https://github.com/PascalHaury/HomeConnect-Local-Auto"
    assert manifest["requirements"] == project["project"]["dependencies"]
    services = yaml.safe_load((package / "services.yaml").read_text(encoding="utf-8"))
    for service in services.values():
        assert service["fields"]["device_id"]["selector"]["device"]["integration"] == DOMAIN


@pytest.mark.parametrize("remove_original_first", [False, True])
async def test_parallel_lifecycle_and_registries(  # noqa: PLR0915
    hass: HomeAssistant,
    mock_appliance: Mock,
    monkeypatch: pytest.MonkeyPatch,
    patch_entity_description: None,
    *,
    remove_original_first: bool,
) -> None:
    """Load both domains, then unload/remove either without affecting its peer."""
    original_runtime = object()
    root = Path(hass.config.path(".storage"))

    class OriginalConfigFlow(ConfigFlow):
        """Synthetic original-domain schema for HA's lifecycle checks."""

        VERSION = 2

    async def setup_original(_hass: HomeAssistant, entry: MockConfigEntry) -> bool:
        entry.runtime_data = original_runtime
        return True

    async def remove_original(_hass: HomeAssistant, entry: MockConfigEntry) -> None:
        def remove_files() -> None:
            for key in (CONF_DESCRIPTION_FILENAME, CONF_FEATURE_FILENAME):
                (root / ORIGINAL_DOMAIN / entry.data[key]).unlink()

        await _hass.async_add_executor_job(remove_files)

    original_module = MockModule(
        ORIGINAL_DOMAIN,
        async_setup_entry=setup_original,
        async_unload_entry=AsyncMock(return_value=True),
        async_remove_entry=remove_original,
        requirements=["homeconnect-websocket==1.5.5"],
    )
    mock_integration(hass, original_module, built_in=False)
    mock_platform(hass, f"{ORIGINAL_DOMAIN}.config_flow", Mock(), built_in=False)
    monkeypatch.setitem(HANDLERS, ORIGINAL_DOMAIN, OriginalConfigFlow)
    original = MockConfigEntry(
        domain=ORIGINAL_DOMAIN, version=2, unique_id=MOCK_TLS_DEVICE_ID, data=MOCK_CONFIG_DATA_2
    )
    ours = MockConfigEntry(
        domain=DOMAIN, version=2, unique_id=original.unique_id, data=MOCK_CONFIG_DATA_2
    )
    original.add_to_hass(hass)
    ours.add_to_hass(hass)
    original_data = deepcopy(dict(original.data))
    original_global = object()
    hass.data[ORIGINAL_DOMAIN] = original_global
    original_service = AsyncMock()
    for service in ("start_program", "set_start_in", "set_finish_in"):
        hass.services.async_register(ORIGINAL_DOMAIN, service, original_service)

    devices = dr.async_get(hass)
    original_device = devices.async_get_or_create(
        config_entry_id=original.entry_id,
        identifiers={(ORIGINAL_DOMAIN, original.unique_id)},
        connections={(dr.CONNECTION_NETWORK_MAC, dr.format_mac(mock_appliance.info["mac"]))},
    )
    entities = er.async_get(hass)
    unique_id = f"{mock_appliance.info['deviceID']}-connection"
    original_entity = entities.async_get_or_create(
        "binary_sensor",
        ORIGINAL_DOMAIN,
        unique_id,
        config_entry=original,
        device_id=original_device.id,
    )
    monkeypatch.setattr(integration, "load_description", Mock(return_value=DEVICE_DESCRIPTION))
    assert await hass.config_entries.async_setup(original.entry_id)
    assert await hass.config_entries.async_setup(ours.entry_id)
    await hass.async_block_till_done()
    worker = ours.runtime_data.coordinator._worker
    our_device = next(
        device
        for device in dr.async_entries_for_config_entry(devices, ours.entry_id)
        if (DOMAIN, ours.unique_id) in device.identifiers
    )
    our_entity_id = entities.async_get_entity_id("binary_sensor", DOMAIN, unique_id)
    assert our_device.id != original_device.id
    assert our_device not in dr.async_entries_for_config_entry(devices, original.entry_id)
    assert original_device not in dr.async_entries_for_config_entry(devices, ours.entry_id)
    assert not our_device.connections
    assert our_entity_id != original_entity.entity_id
    assert entities.async_get(our_entity_id).device_id == our_device.id
    our_entities = er.async_entries_for_config_entry(entities, ours.entry_id)
    assert {entity.domain for entity in our_entities} == set(integration.PLATFORMS)
    for entity in our_entities:
        peer = entities.async_get_or_create(
            entity.domain,
            ORIGINAL_DOMAIN,
            entity.unique_id,
            suggested_object_id=entity.entity_id.split(".", 1)[1],
            config_entry=original,
            device_id=original_device.id,
        )
        assert peer.entity_id != entity.entity_id
        assert entities.async_get(entity.entity_id).config_entry_id == ours.entry_id
    assert original.runtime_data is original_runtime
    assert ours.runtime_data is not original_runtime
    assert hass.data[ORIGINAL_DOMAIN] is original_global
    assert hass.data[integration.HC_KEY] is not original_global
    assert hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, ours.unique_id) is ours
    assert (
        hass.config_entries.async_entry_for_domain_unique_id(ORIGINAL_DOMAIN, ours.unique_id)
        is original
    )

    for service in ("start_program", "set_start_in", "set_finish_in"):
        assert hass.services.has_service(DOMAIN, service)
        assert hass.services.has_service(ORIGINAL_DOMAIN, service)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "start_program", {ATTR_DEVICE_ID: original_device.id}, blocking=True
        )
    original_service.assert_not_awaited()

    # Actual new-domain writes and removal use the same relative names as the old store.
    names = [ours.data[CONF_DESCRIPTION_FILENAME], ours.data[CONF_FEATURE_FILENAME]]

    def write_profiles() -> None:
        for name in names:
            config_flow.write_file(root / DOMAIN, name, b"new synthetic profile")
            config_flow.write_file(root / ORIGINAL_DOMAIN, name, b"original synthetic profile")

    await hass.async_add_executor_job(write_profiles)
    if remove_original_first:
        assert await hass.config_entries.async_unload(original.entry_id)
        assert ours.state is ConfigEntryState.LOADED
        assert not worker.done()
        assert await hass.config_entries.async_remove(original.entry_id)
        assert entities.async_get(our_entity_id) is not None
        assert all((root / DOMAIN / name).exists() for name in names)
        assert hass.services.has_service(DOMAIN, "start_program")
    else:
        assert await hass.config_entries.async_reload(ours.entry_id)
        assert worker.cancelled()
        assert await hass.config_entries.async_set_disabled_by(
            ours.entry_id, ConfigEntryDisabler.USER
        )
        assert original.state is ConfigEntryState.LOADED
        assert await hass.config_entries.async_set_disabled_by(ours.entry_id, None)

    final_worker = ours.runtime_data.coordinator._worker
    assert await hass.config_entries.async_unload(ours.entry_id)
    assert final_worker.cancelled()
    assert await hass.config_entries.async_remove(ours.entry_id)
    assert all(not (root / DOMAIN / name).exists() for name in names)
    if not remove_original_first:
        assert all(
            (root / ORIGINAL_DOMAIN / name).read_bytes() == b"original synthetic profile"
            for name in names
        )
    assert hass.data[ORIGINAL_DOMAIN] is original_global
    assert dict(original.data) == original_data
    await hass.services.async_call(ORIGINAL_DOMAIN, "start_program", {}, blocking=True)
    original_service.assert_awaited_once()
    if not remove_original_first:
        assert original.state is ConfigEntryState.LOADED
        assert entities.async_get(original_entity.entity_id) is not None
        assert devices.async_get(original_device.id) in dr.async_entries_for_config_entry(
            devices, original.entry_id
        )


async def test_discovery_does_not_take_over_original(
    hass: HomeAssistant,
    mock_setup_entry: AsyncMock,
) -> None:
    """An original entry neither suppresses our suggestion nor receives address updates."""
    original = MockConfigEntry(
        domain=ORIGINAL_DOMAIN, unique_id=MOCK_TLS_DEVICE_ID, data={CONF_HOST: "192.0.2.1"}
    )
    original.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=MOCK_ZEROCONF_DATA
    )
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "user"
    hass.config_entries.flow.async_abort(result["flow_id"])
    ours = MockConfigEntry(
        domain=DOMAIN, unique_id=original.unique_id, data={CONF_HOST: "192.0.2.2"}
    )
    ours.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=MOCK_ZEROCONF_DATA
    )
    assert result["reason"] == "already_configured"
    assert ours.data[CONF_HOST] == "192.0.2.2"
    assert original.data[CONF_HOST] == "192.0.2.1"
    mock_setup_entry.assert_not_awaited()


async def test_zeroconf_dispatches_to_both_domains(hass: HomeAssistant) -> None:
    """HA's shared listener fans out a service advertisement to both matching domains."""
    service_type = HOME_CONNECT_SERVICE
    with (
        patch(
            "homeassistant.components.zeroconf.discovery.info_from_service",
            return_value=MOCK_ZEROCONF_DATA,
        ),
        patch(
            "homeassistant.components.zeroconf.discovery.discovery_flow.async_create_flow"
        ) as create,
    ):
        discovery = ZeroconfDiscovery(
            hass,
            Mock(),
            {service_type: [{"domain": ORIGINAL_DOMAIN}, {"domain": DOMAIN}]},
            {},
            {},
            Mock(),
        )
        discovery._async_process_service_update(Mock(), service_type, MOCK_ZEROCONF_DATA.name)
    assert [call.args[1] for call in create.call_args_list] == [ORIGINAL_DOMAIN, DOMAIN]


async def test_shared_library_instances_stay_independent() -> None:
    """Creating and closing our adapter does not replace the original library's session."""
    logger = logging.getLogger("homeconnect_websocket")
    logger_state = (logger.level, logger.propagate, list(logger.handlers))
    original = HomeAppliance(DEVICE_DESCRIPTION, "192.0.2.1", "test", "old", "PSK_KEY")
    original_session = original.session
    ours = LocalAppliance(
        description=DEVICE_DESCRIPTION,
        host="192.0.2.1",
        app_name="test",
        app_id="new",
        psk64="PSK_KEY",
    )
    try:
        assert type(original_session) is HCSessionReconnect
        assert type(ours.session) is LocalSession
        assert original.session is original_session
        assert original._task_manager is not ours._task_manager
        assert original.session._socket is not ours.session._socket
    finally:
        await ours.close()
        await original.close()
    assert original.session is original_session
    assert (logger.level, logger.propagate, logger.handlers) == logger_state


@pytest.mark.parametrize("name", ["../homeconnect_ws/keep.xml", "/outside.xml"])
def test_profile_paths_cannot_escape_storage(tmp_path: Path, name: str) -> None:
    """Loading, writing and removal must not follow references outside our store."""
    with pytest.raises(ValueError, match="inside integration storage"):
        profile_path(tmp_path / DOMAIN, name)


async def test_removal_preserves_escaping_original_profile(
    hass: HomeAssistant,
) -> None:
    """Reject both file deletions when one stored reference points at the original domain."""
    root = Path(hass.config.path(".storage"))
    await hass.async_add_executor_job(
        config_flow.write_file, root / ORIGINAL_DOMAIN, "keep.xml", b"original"
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={
            CONF_DESCRIPTION_FILENAME: "../homeconnect_ws/keep.xml",
            CONF_FEATURE_FILENAME: "keep.xml",
        },
    )
    await integration.async_remove_entry(hass, entry)
    assert (root / ORIGINAL_DOMAIN / "keep.xml").read_bytes() == b"original"


@pytest.mark.parametrize("link_root", [False, True])
def test_profile_paths_reject_symlinks_to_original(
    tmp_path: Path,
    *,
    link_root: bool,
) -> None:
    """Neither a symlinked root nor a symlinked profile may alias the original store."""
    original = tmp_path / ORIGINAL_DOMAIN
    original.mkdir()
    (original / "keep.xml").write_bytes(b"original")
    root = tmp_path / DOMAIN
    if link_root:
        root.symlink_to(original, target_is_directory=True)
    else:
        root.mkdir()
        (root / "keep.xml").symlink_to(original / "keep.xml")
    with pytest.raises(ValueError, match="inside integration storage"):
        config_flow.write_file(root, "keep.xml", b"replacement")
    assert (original / "keep.xml").read_bytes() == b"original"
