"""Frontend-facing authorization URLs, translations and automatic HTTP/event advancement."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from string import Formatter
from typing import TYPE_CHECKING

import pytest
from custom_components.homeconnect_local_auto import auth, cloud
from custom_components.homeconnect_local_auto.const import DOMAIN
from homeassistant.data_entry_flow import EVENT_DATA_ENTRY_FLOW_PROGRESSED
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.setup import async_setup_component

from .test_device_auth import DEVICE_RESPONSE
from .test_native_onboarding import (
    device_flow_setup,  # noqa: F401
    mock_assets,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from aiohttp.test_utils import TestClient
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

TRANSLATIONS = Path(__file__).resolve().parents[1] / "custom_components" / DOMAIN / "translations"


@pytest.mark.parametrize("language", sorted(path.stem for path in TRANSLATIONS.glob("*.json")))
def test_authorization_progress_translation_contract(language: str) -> None:
    """Use the frontend's progress action path and complete URL, never a user-code prompt."""
    translations = json.loads((TRANSLATIONS / f"{language}.json").read_text(encoding="utf-8"))
    content = translations["config"]["progress"]["authorize_device"]
    fields = {name for _, name, _, _ in Formatter().parse(content) if name}
    assert fields == {"verification_uri_complete"}
    rendered = content.format(
        verification_uri_complete=DEVICE_RESPONSE["verification_uri_complete"]
    )
    assert f"]({DEVICE_RESPONSE['verification_uri_complete']})" in rendered
    assert "**" in rendered
    assert "{user_code}" not in content
    assert "{verification_uri}" not in content
    assert translations["config"]["step"]["device_auth"]["description"]
    assert "device_auth" not in translations["config"]


@pytest.mark.parametrize("language", sorted(path.stem for path in TRANSLATIONS.glob("*.json")))
def test_config_translation_schema_keys(language: str) -> None:
    """Reject unknown config keys using the allowed keys exported by actual Hassfest."""
    reference = json.loads(
        (Path(__file__).parent / "fixtures/hassfest_translation_config_keys.json").read_text(
            encoding="utf-8"
        )
    )
    translations = json.loads((TRANSLATIONS / f"{language}.json").read_text(encoding="utf-8"))
    assert set(translations["config"]) <= set(reference["config_keys"])


@pytest.mark.usefixtures("socket_enabled", "device_flow_setup")
@pytest.mark.parametrize("cancel", [False, True])
async def test_frontend_http_event_contract_advances_without_submit(  # noqa: PLR0915
    hass: HomeAssistant,
    hass_client: Callable,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
    *,
    cancel: bool,
) -> None:
    """The native frontend needs only its initial POST, event-driven GETs and selection."""
    assert await async_setup_component(hass, "config", {})
    client: TestClient = await hass_client()
    mock_assets(aioclient_mock)
    consent = asyncio.Event()
    download_allowed = asyncio.Event()
    enumerate_appliances = cloud.ProfileClient.appliances

    async def download(self: cloud.ProfileClient) -> list[dict]:
        await download_allowed.wait()
        return await enumerate_appliances(self)

    monkeypatch.setattr(cloud.ProfileClient, "appliances", download)
    poll = auth.DeviceAuthorization.poll

    async def authorize(self: auth.DeviceAuthorization) -> str:
        await consent.wait()
        return await poll(self)

    monkeypatch.setattr(auth.DeviceAuthorization, "poll", authorize)
    events = []
    unsubscribe = hass.bus.async_listen(EVENT_DATA_ENTRY_FLOW_PROGRESSED, events.append)
    response = await client.post("/api/config/config_entries/flow", json={"handler": DOMAIN})
    assert response.status == 200
    external = await response.json()
    assert external["type"] == "external"
    assert external["url"] == DEVICE_RESPONSE["verification_uri_complete"]
    assert external["description_placeholders"] == {"verification_uri_complete": external["url"]}
    assert "data_schema" not in external
    flow_id = external["flow_id"]
    flow = hass.config_entries.flow._progress[flow_id]
    resource = f"/api/config/config_entries/flow/{flow_id}"
    try:
        if cancel:
            task, authorization = flow._auth_task, flow._authorization
            response = await client.delete(resource)
            assert response.status == 200
            await hass.async_block_till_done()
            assert task.cancelled()
            assert not authorization._device_code
            assert not flow._login_display
            assert not flow._access_token
            assert aioclient_mock.call_count == 1
            return
        consent.set()
        await flow._auth_task
        await hass.async_block_till_done()
        assert any(
            event.data.get("flow_id") == flow_id and event.data.get("refresh") for event in events
        )
        response = await client.get(resource)
        download = await response.json()
        assert download["type"] == "progress"
        assert download["progress_action"] == "download_profiles"
        download_allowed.set()
        await flow._download_task
        await hass.async_block_till_done()
        response = await client.get(resource)
        selection = await response.json()
        assert selection["type"] == "form"
        assert selection["step_id"] == "cloud_devices"
        assert flow._access_token == ""
        assert flow._authorization is None
        response = await client.delete(resource)
        assert response.status == 200
    finally:
        if flow_id in hass.config_entries.flow._progress:
            hass.config_entries.flow.async_abort(flow_id)
        await hass.async_block_till_done()
        unsubscribe()


@pytest.mark.usefixtures("device_flow_setup")
async def test_start_preserves_complete_uri(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """The full provider-issued URL, including its code/query, survives authorization start."""
    authorization = auth.DeviceAuthorization(async_get_clientsession(hass))
    display = await authorization.start()
    assert display == {"verification_uri_complete": DEVICE_RESPONSE["verification_uri_complete"]}
    authorization.clear()
