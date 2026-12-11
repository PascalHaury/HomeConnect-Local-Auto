"""Synthetic Device Flow, native assets and batch onboarding; no real provider account."""

from __future__ import annotations

import asyncio
import io
from base64 import urlsafe_b64encode
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING
from zipfile import ZipFile

import pytest
from custom_components.homeconnect_local_auto import (
    auth,
    cloud,
    config_flow,
    onboarding,
    profiles,
    storage,
)
from custom_components.homeconnect_local_auto.const import (
    CONF_APPLIANCE_INFO,
    CONF_DESCRIPTION_FILENAME,
    CONF_FEATURE_FILENAME,
    CONF_PSK,
    DOMAIN,
)
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.common import MockConfigEntry

from . import MockAppliance
from .const import MOCK_CONFIG_DATA_1, MOCK_CONFIG_DATA_2

if TYPE_CHECKING:
    from unittest.mock import AsyncMock, Mock

    from homeassistant.core import HomeAssistant
    from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

KEY = urlsafe_b64encode(b"synthetic-key-for-native-profile!"[:32]).decode()
IV = urlsafe_b64encode(b"synthetic-iv-1234"[:16]).decode()
TOKEN = "synthetic-opaque-token"  # noqa: S105
DESCRIPTION = b"""<device><description><brand>Synthetic</brand><type>Dishwasher</type>
<model>Test</model><version>1</version><revision>0</revision></description></device>"""
FEATURES = b"""<featureMappingFile><featureDescription><feature refUID="1">Test.Feature</feature>
</featureDescription><errorDescription><error refEID="1">Test.Error</error></errorDescription>
<enumDescriptionList><enumDescription refENID="1"><enumMember refValue="1">One</enumMember>
</enumDescription></enumDescriptionList></featureMappingFile>"""


def metadata(ha_id: str = "synthetic-1") -> dict:
    """Produce an appliance with no production identifiers or credentials."""
    return {"haId": ha_id, "type": "Dishwasher", "brand": "Synthetic", "vib": "Test"}


def archive(ha_id: str = "synthetic-1", *, description: bytes = DESCRIPTION) -> bytes:
    """Model the provider's IDDF ZIP without writing intermediate files."""
    result = io.BytesIO()
    with ZipFile(result, "w") as zipped:
        zipped.writestr(f"{ha_id}_DeviceDescription.xml", description)
        zipped.writestr(f"{ha_id}_FeatureMapping.xml", FEATURES)
    return result.getvalue()


def mock_assets(
    aioclient_mock: AiohttpClientMocker,
    *,
    count: int = 1,
) -> None:
    """Mock the complete actual endpoint chain, not a fake profile downloader."""
    api, assets = cloud.REGIONS["EU"]
    aioclient_mock.post(
        api + "/security/oauth/token",
        json={
            "access_token": TOKEN,
            "expires_in": 3600,
            "token_type": "Bearer",
            "refresh_token": "synthetic-refresh-must-be-discarded",
        },
    )
    aioclient_mock.get(
        api + "/api/homeappliances",
        json={"data": {"homeappliances": [metadata(f"synthetic-{i + 1}") for i in range(count)]}},
    )
    for i in range(count):
        ha_id = f"synthetic-{i + 1}"
        aioclient_mock.get(
            assets + f"/api/appliance/v2/appliances/{ha_id}/encryption-information",
            json={"tls": {"key": KEY}},
        )
        aioclient_mock.get(assets + f"/api/iddf/v1/iddf/{ha_id}", content=archive(ha_id))


@pytest.fixture(autouse=True)
def device_flow_setup(aioclient_mock: AiohttpClientMocker, monkeypatch: pytest.MonkeyPatch) -> None:
    """Use a synthetic identity even when a private build is provisioned."""
    monkeypatch.setattr(auth, "PROJECT_CLIENT_ID", "synthetic-client")
    aioclient_mock.post(
        cloud.REGIONS["EU"][0] + "/security/oauth/device_authorization",
        json={
            "device_code": "synthetic-device-code",
            "user_code": "TEST-CODE",
            "verification_uri": "https://api.home-connect.com/security/oauth/device_verify",
            "expires_in": 600,
            "interval": 0.001,
        },
    )


async def start_login(hass: HomeAssistant) -> dict:
    """Exercise the normal menu, login confirmation and HA Device Flow progress."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"][0] == "login"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "login"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    assert result["step_id"] == "device_auth"
    return result


async def finish_login(hass: HomeAssistant, result: dict) -> dict:
    """Wait for owned authorization/download tasks through HA progress transitions."""
    for _ in range(8):
        if result["type"] is FlowResultType.SHOW_PROGRESS:
            flow = hass.config_entries.flow._progress[result["flow_id"]]
            task = flow._auth_task if result["step_id"] == "device_auth" else flow._download_task
            await task
        elif result["type"] is not FlowResultType.SHOW_PROGRESS_DONE:
            return result
        result = await hass.config_entries.flow.async_configure(result["flow_id"])
    pytest.fail("Progress did not finish")


async def test_login_never_prompts_users_for_developer_registration(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing project authorization is stated honestly, without fake/default credentials."""
    monkeypatch.setattr(auth, "PROJECT_CLIENT_ID", "")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "login"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "login"
    assert result["errors"] == {"base": "native_login_unavailable"}
    assert {str(key) for key in result["data_schema"].schema} == set()


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (400, "invalid_response"),
        (401, "invalid_auth"),
        (403, "permission_denied"),
        (429, "rate_limited"),
        (500, "provider_unavailable"),
        (302, "provider_unavailable"),
    ],
)
async def test_auth_errors_are_redacted(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
    status: int,
    reason: str,
) -> None:
    """Invalid/expired codes and service failures never expose response bodies."""
    aioclient_mock.post(
        cloud.REGIONS["EU"][0] + "/security/oauth/token",
        status=status,
        text="synthetic-password-and-token-must-not-leak",
    )
    result = await finish_login(hass, await start_login(hass))
    assert result["reason"] == reason
    assert "synthetic-secret-code" not in caplog.text
    assert "synthetic-password-and-token" not in caplog.text


@pytest.mark.parametrize("body", [b"not json", b"[]", b"{}", b'{"access_token":12}'])
async def test_malformed_token_response(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    body: bytes,
) -> None:
    """Incomplete token objects are not accepted as an authenticated account."""
    aioclient_mock.post(cloud.REGIONS["EU"][0] + "/security/oauth/token", content=body)
    result = await finish_login(hass, await start_login(hass))
    assert result["reason"] == "invalid_response"


@pytest.mark.parametrize(
    "body", [{}, {"appliances": {}}, {"appliances": [12]}, {"appliances": [metadata(), metadata()]}]
)
async def test_invalid_enumeration(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    body: dict,
) -> None:
    """Reject malformed and duplicate appliance identities rather than guessing matches."""
    aioclient_mock.get(
        cloud.REGIONS["EU"][0] + "/api/homeappliances",
        json={"data": {"homeappliances": body.get("appliances", {})}},
    )
    client = cloud.ProfileClient(async_get_clientsession(hass), "EU", TOKEN)
    with pytest.raises(cloud.CloudError):
        await client.appliances()
    client.clear()
    assert client._token == ""


@pytest.mark.parametrize("mode", ["TLS", "AES"])
def test_native_profile_validation(mode: str) -> None:
    """The existing real parser validates synthetic XML and TLS/AES parameters."""
    keys = {"tls": {"key": KEY}} if mode == "TLS" else {"aes": {"key": KEY, "iv": IV}}
    profile = profiles.native_profile(metadata(), keys, archive())
    assert profile["info"]["connectionType"] == mode
    assert profile["info"]["haId"] == "synthetic-1"


@pytest.mark.parametrize("keys", [{}, {"tls": {"key": "wrong"}}, {"aes": {"key": KEY}}])
def test_invalid_communication_keys(keys: dict) -> None:
    """Missing keys and AES IVs cannot enter config entries or storage."""
    with pytest.raises(cloud.CloudError, match="invalid_profile"):
        profiles.native_profile(metadata(), keys, archive())


@pytest.mark.parametrize(
    "contents",
    [
        b"bad zip",
        archive("different-id"),
        archive(description=b"<broken>"),
        archive(description=b"<!DOCTYPE device><device/>"),
    ],
)
def test_invalid_profile_assets(contents: bytes) -> None:
    """Reject wrong-appliance XML pairs, malformed XML and entity declarations."""
    with pytest.raises(cloud.CloudError, match="invalid_profile"):
        profiles.native_profile(metadata(), {"tls": {"key": KEY}}, contents)


async def test_request_timeout_and_size_bound(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Bound both waiting and expanded response memory."""
    session = async_get_clientsession(hass)
    aioclient_mock.get("https://eu.services.home-connect.com/test-timeout", exc=TimeoutError)
    with pytest.raises(cloud.CloudError, match="cloud_timeout"):
        await cloud.request_bytes(
            session, "GET", "https://eu.services.home-connect.com/test-timeout", operation="profile"
        )
    aioclient_mock.get("https://eu.services.home-connect.com/test-size", content=b"12345")
    with pytest.raises(cloud.CloudError, match="invalid_response"):
        await cloud.request_bytes(
            session,
            "GET",
            "https://eu.services.home-connect.com/test-size",
            operation="profile",
            limit=4,
        )


async def test_multiple_appliance_setup_and_runtime_offline(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
    mock_setup_entry: AsyncMock,
    tmp_path: Path,
) -> None:
    """Both entries get separate real files and only local config, including no OAuth tokens."""
    mock_assets(aioclient_mock, count=2)
    hass.config.config_dir = str(tmp_path)
    monkeypatch.setattr(
        config_flow, "HomeAppliance", MockAppliance({"deviceID": "synthetic-local"})
    )
    monkeypatch.setattr(config_flow, "_cached_appliance_host", lambda _hass, _id: "192.0.2.1")
    result = await finish_login(hass, await start_login(hass))
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"appliances": ["synthetic-1", "synthetic-2"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    entries = hass.config_entries.async_entries(DOMAIN)
    assert {entry.unique_id for entry in entries} == {"synthetic-1", "synthetic-2"}
    assert mock_setup_entry.await_count == 2
    for entry in entries:
        assert "token" not in entry.data
        assert "auth_implementation" not in entry.data
        assert entry.data[CONF_HOST] == "192.0.2.1"
        assert entry.data[CONF_PSK] == KEY
        assert entry.data[CONF_APPLIANCE_INFO]["deviceID"] == entry.unique_id
        for field in (CONF_DESCRIPTION_FILENAME, CONF_FEATURE_FILENAME):
            path = Path(hass.config.path(".storage", DOMAIN, entry.data[field]))
            assert await hass.async_add_executor_job(path.is_file)
    assert entries[0].data[CONF_DESCRIPTION_FILENAME] != entries[1].data[CONF_DESCRIPTION_FILENAME]


async def test_cancel_profile_download(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Closing setup cancels owned cloud work and clears all in-memory onboarding data."""
    mock_assets(aioclient_mock)
    waiting = asyncio.Event()
    started = asyncio.Event()

    async def stalled(_self: cloud.ProfileClient) -> list:
        started.set()
        await waiting.wait()
        return []

    monkeypatch.setattr(cloud.ProfileClient, "appliances", stalled)
    result = await start_login(hass)
    flow = hass.config_entries.flow._progress[result["flow_id"]]
    await flow._auth_task
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    flow = hass.config_entries.flow._progress[result["flow_id"]]
    await started.wait()
    task = flow._download_task
    hass.config_entries.flow.async_abort(result["flow_id"])
    await hass.async_block_till_done()
    assert task.cancelled()
    assert flow._authorization is None
    assert flow._access_token == ""
    assert not flow.appliances
    assert not hass.config_entries.async_entries(DOMAIN)


@pytest.mark.parametrize("version", [1, 2])
async def test_local_runtime_does_not_consult_cloud(
    hass: HomeAssistant,
    mock_appliance: Mock,
    aioclient_mock: AiohttpClientMocker,
    version: int,
    tmp_path: Path,
) -> None:
    """An entry initializes, reloads and unloads with no cloud token or network responses."""
    hass.config.config_dir = str(tmp_path)
    data = deepcopy(MOCK_CONFIG_DATA_1)
    if version == 2:
        data = deepcopy(MOCK_CONFIG_DATA_2)
        data[CONF_DESCRIPTION_FILENAME] = "owned/description.xml"
        data[CONF_FEATURE_FILENAME] = "owned/features.xml"
        await hass.async_add_executor_job(
            storage.write_native_profile,
            Path(hass.config.path(".storage", DOMAIN)),
            data[CONF_DESCRIPTION_FILENAME],
            data[CONF_FEATURE_FILENAME],
            DESCRIPTION,
            FEATURES,
        )
    entry = MockConfigEntry(domain=DOMAIN, version=version, unique_id="synthetic-local", data=data)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert aioclient_mock.call_count == 0


async def test_partial_download_keeps_valid_appliance(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """One unavailable profile cannot discard successfully retrieved siblings."""
    api, assets = cloud.REGIONS["EU"]
    aioclient_mock.post(
        api + "/security/oauth/token", json={"access_token": TOKEN, "expires_in": 3600}
    )
    aioclient_mock.get(
        api + "/api/homeappliances",
        json={"data": {"homeappliances": [metadata("unavailable"), metadata()]}},
    )
    aioclient_mock.get(
        assets + "/api/appliance/v2/appliances/unavailable/encryption-information", status=503
    )
    aioclient_mock.get(
        assets + "/api/appliance/v2/appliances/synthetic-1/encryption-information",
        json={"tls": {"key": KEY}},
    )
    aioclient_mock.get(assets + "/api/iddf/v1/iddf/synthetic-1", content=archive())
    result = await finish_login(hass, await start_login(hass))
    flow = hass.config_entries.flow._progress[result["flow_id"]]
    assert set(flow.appliances) == {"synthetic-1"}
    assert result["description_placeholders"]["failed"] == "1"
    hass.config_entries.flow.async_abort(result["flow_id"])


async def test_existing_entries_are_domain_scoped_during_cloud_enumeration(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Skip our existing appliance, while an original-domain entry never blocks adding another."""
    MockConfigEntry(domain=DOMAIN, unique_id="synthetic-1", data={}).add_to_hass(hass)
    original = MockConfigEntry(
        domain="homeconnect_ws", unique_id="synthetic-2", data={"keep": True}
    )
    original.add_to_hass(hass)
    mock_assets(aioclient_mock, count=2)
    result = await finish_login(hass, await start_login(hass))
    flow = hass.config_entries.flow._progress[result["flow_id"]]
    assert set(flow.appliances) == {"synthetic-2"}
    assert aioclient_mock.call_count == 5
    assert original.data == {"keep": True}
    hass.config_entries.flow.async_abort(result["flow_id"])


@pytest.mark.parametrize("skip", [False, True])
async def test_offline_appliance_can_be_deferred_without_losing_batch(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
    mock_setup_entry: AsyncMock,
    tmp_path: Path,
    *,
    skip: bool,
) -> None:
    """An offline first appliance can be skipped or saved for later reconnect."""
    mock_assets(aioclient_mock, count=2)
    hass.config.config_dir = str(tmp_path)
    appliance = MockAppliance({"deviceID": "synthetic-local"})
    appliance._connect.side_effect = [OSError, None]
    monkeypatch.setattr(config_flow, "HomeAppliance", appliance)
    result = await finish_login(hass, await start_login(hass))
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"appliances": ["synthetic-1", "synthetic-2"]}
    )
    assert result["step_id"] == "native_host"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"skip": skip, "add_when_available": not skip}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    assert len(hass.config_entries.async_entries(DOMAIN)) == (1 if skip else 2)
    assert mock_setup_entry.await_count == (1 if skip else 2)


def test_native_storage_rolls_back_partial_pair(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A second-file write failure cannot leave a half-installed profile."""
    original = Path.write_bytes

    def fail_features(path: Path, data: bytes) -> int:
        if path.name == "features.xml":
            message = "synthetic write failure"
            raise OSError(message)
        return original(path, data)

    monkeypatch.setattr(Path, "write_bytes", fail_features)
    with pytest.raises(OSError, match="synthetic write failure"):
        storage.write_native_profile(
            tmp_path, "owned/description.xml", "owned/features.xml", b"a", b"b"
        )
    assert not (tmp_path / "owned").exists()


async def test_native_reauth_preserves_entry_and_profile_references(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
    mock_setup_entry: AsyncMock,
) -> None:
    """Refresh only the explicitly selected new-domain entry, without replacing XML references."""
    mock_assets(aioclient_mock)
    entry = MockConfigEntry(
        domain=DOMAIN, version=2, unique_id="synthetic-1", data=MOCK_CONFIG_DATA_2
    )
    entry.add_to_hass(hass)
    old_paths = (entry.data[CONF_DESCRIPTION_FILENAME], entry.data[CONF_FEATURE_FILENAME])
    monkeypatch.setattr(
        config_flow, "HomeAppliance", MockAppliance({"deviceID": "synthetic-local"})
    )
    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "login"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    result = await finish_login(hass, result)
    assert result["reason"] == "reauth_successful"
    assert entry.unique_id == "synthetic-1"
    assert entry.data[CONF_PSK] == KEY
    assert old_paths == (entry.data[CONF_DESCRIPTION_FILENAME], entry.data[CONF_FEATURE_FILENAME])
    assert "token" not in entry.data


async def test_cloud_download_budget_expires(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An entire stalled account download is bounded and disposes its transient token."""
    mock_assets(aioclient_mock)
    monkeypatch.setattr(onboarding, "DOWNLOAD_BUDGET", 0.01)

    async def stalled(_self: cloud.ProfileClient, _id: str) -> tuple:
        await asyncio.Event().wait()
        return ({}, b"")

    monkeypatch.setattr(cloud.ProfileClient, "profile", stalled)
    result = await finish_login(hass, await start_login(hass))
    assert result["reason"] == "cloud_timeout"


def test_native_archive_bounds_and_path_safety(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject unsafe member names, duplicate pairs and oversized decompressed documents."""
    data = io.BytesIO()
    with ZipFile(data, "w") as zipped:
        zipped.writestr("../synthetic-1_DeviceDescription.xml", DESCRIPTION)
        zipped.writestr("synthetic-1_FeatureMapping.xml", FEATURES)
    with pytest.raises(cloud.CloudError, match="invalid_profile"):
        profiles.native_profile(metadata(), {"tls": {"key": KEY}}, data.getvalue())
    monkeypatch.setattr(profiles, "MAX_PROFILE_BYTES", 10)
    with pytest.raises(cloud.CloudError, match="invalid_profile"):
        profiles.native_profile(metadata(), {"tls": {"key": KEY}}, archive())


def test_existing_profile_directory_is_never_overwritten(tmp_path: Path) -> None:
    """A rare folder collision leaves the existing entry's profile bytes intact."""
    folder = tmp_path / "owned"
    folder.mkdir()
    (folder / "description.xml").write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        storage.write_native_profile(
            tmp_path, "owned/description.xml", "owned/features.xml", b"new", b"new"
        )
    assert (folder / "description.xml").read_bytes() == b"existing"


@pytest.mark.parametrize("conflict_index", [0, 1])
async def test_competing_entry_preserved_and_unreferenced_files_removed(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
    mock_setup_entry: AsyncMock,
    tmp_path: Path,
    conflict_index: int,
) -> None:
    """A duplicate appearing during validation neither takes over an entry nor leaks files."""
    hass.config.config_dir = str(tmp_path)
    mock_assets(aioclient_mock, count=2)
    appliance = MockAppliance({"deviceID": "synthetic-local"})
    competitor = MockConfigEntry(
        domain=DOMAIN, version=2, unique_id=f"synthetic-{conflict_index + 1}", data={"keep": True}
    )
    calls = 0

    async def connect() -> None:
        nonlocal calls
        if calls == conflict_index:
            competitor.add_to_hass(hass)
        calls += 1

    appliance._connect.side_effect = connect
    monkeypatch.setattr(config_flow, "HomeAppliance", appliance)
    result = await finish_login(hass, await start_login(hass))
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"appliances": ["synthetic-1", "synthetic-2"]}
    )
    if conflict_index == 0:
        assert result["type"] is FlowResultType.CREATE_ENTRY
    else:
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "onboarding_complete"
        assert result["description_placeholders"]["configured"] == "1"
    assert competitor.data == {"keep": True}
    assert len(hass.config_entries.async_entries(DOMAIN)) == 2
    files = await hass.async_add_executor_job(
        lambda: list((tmp_path / ".storage" / DOMAIN).rglob("*.xml"))
    )
    assert len(files) == 2
