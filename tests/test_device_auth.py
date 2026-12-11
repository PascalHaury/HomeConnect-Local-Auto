"""Synthetic production-shaped Device Flow and polling lifecycle regressions."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock

import pytest
from custom_components.homeconnect_local_auto import auth, cloud
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .test_native_onboarding import KEY, TOKEN, finish_login, mock_assets, start_login

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

DEVICE_RESPONSE = {
    "device_code": "synthetic-device-code",
    "user_code": "TEST-CODE",
    "verification_uri": "https://api.home-connect.com/security/oauth/device_verify",
    "verification_uri_complete": "https://api.home-connect.com/security/oauth/device_verify?code=TEST-CODE",
    "expires_in": 600,
    "interval": 5,
}
TOKEN_RESPONSE = {"access_token": TOKEN, "expires_in": 3600, "token_type": "Bearer"}


@pytest.fixture(autouse=True)
def synthetic_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never exercise a real project identity in regression tests."""
    monkeypatch.setattr(auth, "PROJECT_CLIENT_ID", "synthetic-client")


async def test_device_flow_wire_contract_and_privacy(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Use the verified grant/scopes and separate public enumeration and asset hosts."""
    aioclient_mock.post(
        cloud.REGIONS["EU"][0] + "/security/oauth/device_authorization",
        json={**DEVICE_RESPONSE, "interval": 0.001},
    )
    mock_assets(aioclient_mock)
    result = await start_login(hass)
    assert result["url"] == DEVICE_RESPONSE["verification_uri_complete"]
    assert result["description_placeholders"] == {
        "verification_uri_complete": DEVICE_RESPONSE["verification_uri_complete"]
    }
    flow = hass.config_entries.flow._progress[result["flow_id"]]
    result = await finish_login(hass, result)
    assert result["step_id"] == "cloud_devices"
    requests = aioclient_mock.mock_calls
    assert requests[0][2] == {"client_id": "synthetic-client", "scope": "IdentifyAppliance Monitor"}
    assert requests[1][2] == {
        "client_id": "synthetic-client",
        "grant_type": "device_code",
        "device_code": "synthetic-device-code",
    }
    for request in requests[:2]:
        assert "Authorization" not in request[3]
        assert "client_secret" not in request[2]
    assert str(requests[2][1]) == "https://api.home-connect.com/api/homeappliances"
    assert requests[2][3]["Authorization"] == f"Bearer {TOKEN}"
    assert flow._authorization is None
    assert flow._access_token == ""
    assert flow._auth_task.result() is None
    assert not flow._login_display
    for secret in (TOKEN, KEY, "synthetic-device-code", "TEST-CODE"):
        assert secret not in caplog.text
    hass.config_entries.flow.async_abort(result["flow_id"])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("device_code", ""),
        ("device_code", 1),
        ("user_code", None),
        ("verification_uri", "http://api.home-connect.com/verify"),
        ("verification_uri", "https://user:password@example.com/verify"),
        ("verification_uri", "https://example.com/)[unsafe](x"),
        ("verification_uri_complete", "javascript:alert(1)"),
        ("verification_uri_complete", None),
        ("verification_uri_complete", ""),
        ("expires_in", 0),
        ("expires_in", True),
        ("expires_in", float("inf")),
        ("expires_in", 10**400),
        ("interval", -1),
        ("interval", False),
        ("interval", "5"),
    ],
)
async def test_invalid_device_response(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    value: object,
) -> None:
    """Reject unsafe links, missing codes and invalid timing before starting a poller."""
    monkeypatch.setattr(
        auth, "request_json", AsyncMock(return_value={**DEVICE_RESPONSE, field: value})
    )
    authorization = auth.DeviceAuthorization(async_get_clientsession(hass))
    with pytest.raises(cloud.CloudError, match="invalid_response"):
        await authorization.start()
    assert authorization._device_code == ""


@pytest.mark.parametrize(
    "changes",
    [
        {"access_token": ""},
        {"access_token": 12},
        {"expires_in": 0},
        {"expires_in": True},
        {"expires_in": float("nan")},
        {"token_type": "Basic"},
        {"scope": "IdentifyAppliance"},
        {"scope": []},
    ],
)
async def test_invalid_token_fields(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    changes: dict,
) -> None:
    """Incomplete tokens and missing requested permissions cannot start downloads."""
    request = AsyncMock(
        side_effect=[{**DEVICE_RESPONSE, "interval": 0.001}, {**TOKEN_RESPONSE, **changes}]
    )
    monkeypatch.setattr(auth, "request_json", request)
    authorization = auth.DeviceAuthorization(async_get_clientsession(hass))
    await authorization.start()
    with pytest.raises(cloud.CloudError, match="invalid_response"):
        await authorization.poll()
    assert not authorization._device_code


async def test_polling_intervals_pending_slowdown_and_timeout(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Default five seconds, persistent +5 slow_down and exponential timeout backoff."""
    response = {key: value for key, value in DEVICE_RESPONSE.items() if key != "interval"}
    request = AsyncMock(
        side_effect=[
            response,
            cloud.CloudError("authorization_pending", "token"),
            cloud.CloudError("slow_down", "token"),
            cloud.CloudError("cloud_timeout", "token"),
            {**TOKEN_RESPONSE, "refresh_token": "discard", "id_token": "discard"},
        ]
    )
    sleeps = AsyncMock()
    monkeypatch.setattr(auth, "request_json", request)
    monkeypatch.setattr(auth, "asyncio", SimpleNamespace(sleep=sleeps, timeout=asyncio.timeout))
    authorization = auth.DeviceAuthorization(async_get_clientsession(hass))
    await authorization.start()
    assert await authorization.poll() == TOKEN
    assert [call.args[0] for call in sleeps.call_args_list] == [5, 5, 10, 20]
    assert not authorization._device_code
    with pytest.raises(cloud.CloudError, match="auth_expired"):
        await authorization.poll()


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        ("access_denied", "auth_cancelled"),
        ("expired_token", "auth_expired"),
        ("invalid_client", "client_rejected"),
        ("unauthorized_client", "client_rejected"),
        ("invalid_scope", "permission_denied"),
        ("unknown-private-error", "invalid_auth"),
        ({"unexpected": "value"}, "invalid_auth"),
    ],
)
async def test_provider_errors_are_terminal_and_redacted(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
    error: object,
    reason: str,
) -> None:
    """Read bounded OAuth error JSON on HTTP 400 without exposing provider descriptions."""
    aioclient_mock.post(
        cloud.REGIONS["EU"][0] + "/security/oauth/device_authorization",
        status=400,
        json={"error": error, "error_description": "private-account-data"},
    )
    authorization = auth.DeviceAuthorization(async_get_clientsession(hass))
    with pytest.raises(cloud.CloudError, match=reason):
        await authorization.start()
    assert aioclient_mock.call_count == 1
    assert "private-account-data" not in caplog.text


async def test_expiry_prevents_late_token_request(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A provider expiry shorter than the interval stops without another request."""
    request = AsyncMock(return_value={**DEVICE_RESPONSE, "expires_in": 0.001})
    monkeypatch.setattr(auth, "request_json", request)
    authorization = auth.DeviceAuthorization(async_get_clientsession(hass))
    await authorization.start()
    with pytest.raises(cloud.CloudError, match="auth_expired"):
        await authorization.poll()
    assert request.await_count == 1
    assert not authorization._device_code


async def test_already_expired_device_code_is_discarded(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An expired attempt discarded before its first poll retains no device code."""
    monkeypatch.setattr(auth, "request_json", AsyncMock(return_value=DEVICE_RESPONSE))
    authorization = auth.DeviceAuthorization(async_get_clientsession(hass))
    await authorization.start()
    authorization._deadline = 0
    with pytest.raises(cloud.CloudError, match="auth_expired"):
        await authorization.poll()
    assert not authorization._device_code


@pytest.mark.parametrize("error", ["authorization_pending", "slow_down"])
async def test_http400_polling_error_contract(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    error: str,
) -> None:
    """OAuth HTTP 400 polling states reach the poller as categorized conditions."""
    url = cloud.REGIONS["EU"][0] + "/security/oauth/token"
    aioclient_mock.post(url, status=400, json={"error": error})
    with pytest.raises(cloud.CloudError, match=error):
        await cloud.request_json(
            async_get_clientsession(hass),
            "POST",
            url,
            operation="token",
            oauth=True,
        )


async def test_cancel_during_inflight_poll_and_concurrent_isolation(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cancel an owned in-flight request without affecting another flow's device code."""
    request = AsyncMock(return_value={**DEVICE_RESPONSE, "interval": 0.001})
    monkeypatch.setattr(auth, "request_json", request)
    first = auth.DeviceAuthorization(async_get_clientsession(hass))
    second = auth.DeviceAuthorization(async_get_clientsession(hass))
    await first.start()
    request.return_value = {**DEVICE_RESPONSE, "device_code": "another-code"}
    await second.start()
    entered = asyncio.Event()

    async def stalled(*args: object, **kwargs: object) -> dict:
        entered.set()
        await asyncio.Event().wait()
        return {}

    monkeypatch.setattr(auth, "request_json", stalled)
    task = asyncio.create_task(first.poll())
    await entered.wait()
    with pytest.raises(cloud.CloudError, match="auth_expired"):
        await first.poll()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not first._device_code
    assert second._device_code == "another-code"
    second.clear()


async def test_flow_abort_cancels_waiting_poller(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Removing setup during the polling interval cancels its task and clears auth."""
    aioclient_mock.post(
        cloud.REGIONS["EU"][0] + "/security/oauth/device_authorization",
        json=DEVICE_RESPONSE,
    )
    result = await start_login(hass)
    flow = hass.config_entries.flow._progress[result["flow_id"]]
    task, authorization = flow._auth_task, flow._authorization
    await asyncio.sleep(0)
    hass.config_entries.flow.async_abort(result["flow_id"])
    await hass.async_block_till_done()
    assert task.cancelled()
    assert not authorization._device_code
    assert not flow._access_token
    assert not flow._login_display
    assert aioclient_mock.call_count == 1
