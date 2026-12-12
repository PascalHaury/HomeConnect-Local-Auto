"""Bounded onboarding-only access to Home Connect appliance assets."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from aiohttp import ClientError, ClientTimeout

if TYPE_CHECKING:
    from aiohttp import ClientSession

REGIONS = {
    "EU": ("https://api.home-connect.com", "https://eu.services.home-connect.com"),
    "NA": ("https://api-rna.home-connect.com", "https://na.services.home-connect.com"),
    "CN": ("https://api.home-connect.cn", "https://cn.services.home-connect.cn"),
}
REQUEST_TIMEOUT = ClientTimeout(total=15, connect=10)
MAX_JSON_BYTES = 1024 * 1024
MAX_PROFILE_BYTES = 16 * 1024 * 1024
MAX_APPLIANCES = 64


class CloudError(Exception):
    """Expose only allowlisted categories, never provider bodies or request URLs."""

    def __init__(self, reason: str, operation: str, status: int | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.operation = operation
        self.status = status


async def request_bytes(  # noqa: PLR0913
    session: ClientSession,
    method: str,
    url: str,
    *,
    operation: str,
    limit: int = MAX_JSON_BYTES,
    headers: dict | None = None,
    data: dict | None = None,
    oauth: bool = False,
) -> bytes:
    """Bound compressed/expanded response reads and reject credential-bearing redirects."""
    try:
        async with session.request(
            method,
            url,
            headers=headers,
            data=data,
            timeout=REQUEST_TIMEOUT,
            allow_redirects=False,
        ) as response:
            if response.status != 200 and not (oauth and response.status == 400):
                reason = "provider_unavailable"
                if response.status in (400, 401):
                    reason = "invalid_auth"
                elif response.status == 403:
                    reason = "permission_denied"
                elif response.status == 404:
                    reason = "unsupported_appliance"
                elif response.status == 429:
                    reason = "rate_limited"
                raise CloudError(reason, operation, response.status)
            body = bytearray()
            async for chunk in response.content.iter_chunked(64 * 1024):
                body.extend(chunk)
                if len(body) > limit:
                    msg = "invalid_response"
                    raise CloudError(msg, operation)
            return bytes(body)
    except TimeoutError:
        msg = "cloud_timeout"
        raise CloudError(msg, operation) from None
    except (ClientError, ValueError, UnicodeError):
        msg = "provider_unavailable"
        raise CloudError(msg, operation) from None


async def request_json(session: ClientSession, method: str, url: str, **kwargs: Any) -> dict:
    """Read a bounded JSON object without reflecting response contents in errors."""
    body = await request_bytes(session, method, url, **kwargs)
    try:
        result = json.loads(body)
    except (ValueError, UnicodeError, RecursionError):
        msg = "invalid_response"
        raise CloudError(msg, kwargs["operation"]) from None
    if not isinstance(result, dict):
        msg = "invalid_response"
        raise CloudError(msg, kwargs["operation"])
    if kwargs.get("oauth") and "error" in result:
        reasons = {
            "authorization_pending": "authorization_pending",
            "slow_down": "slow_down",
            "access_denied": "auth_cancelled",
            "expired_token": "auth_expired",
            "invalid_scope": "permission_denied",
            "unauthorized_client": "client_rejected",
            "invalid_client": "client_rejected",
            "temporarily_unavailable": "provider_unavailable",
            "server_error": "provider_unavailable",
        }
        error = result["error"]
        reason = reasons.get(error, "invalid_auth") if isinstance(error, str) else "invalid_auth"
        if reason in ("authorization_pending", "slow_down") and kwargs["operation"] != "token":
            reason = "invalid_response"
        raise CloudError(reason, kwargs["operation"])
    return result


class ProfileClient:
    """Use a transient bearer token only during explicitly requested onboarding."""

    def __init__(self, session: ClientSession, region: str, token: str) -> None:
        self._session = session
        self._base = REGIONS[region][1]
        self._api = REGIONS[region][0]
        self._token = token

    def clear(self) -> None:
        """Drop the token after onboarding; never retain or refresh it for local runtime."""
        self._token = ""

    async def appliances(self) -> list[dict]:
        """Enumerate non-demo appliances, rejecting ambiguous identities."""
        data = await request_json(
            self._session,
            "GET",
            self._api + "/api/homeappliances",
            operation="enumeration",
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/vnd.bsh.sdk.v1+json",
            },
        )
        payload = data.get("data")
        appliances = payload.get("homeappliances") if isinstance(payload, dict) else None
        if not isinstance(appliances, list) or len(appliances) > MAX_APPLIANCES:
            msg = "invalid_response"
            raise CloudError(msg, "enumeration")
        results = []
        ids = set()
        for appliance in appliances:
            if not isinstance(appliance, dict):
                msg = "invalid_response"
                raise CloudError(msg, "enumeration")
            if appliance.get("isDemo"):
                continue
            ha_id = appliance.get("haId")
            if not isinstance(ha_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", ha_id):
                msg = "invalid_response"
                raise CloudError(msg, "enumeration")
            if ha_id in ids:
                msg = "duplicate_appliance"
                raise CloudError(msg, "enumeration")
            ids.add(ha_id)
            results.append(appliance)
        return results

    async def _json(self, path: str, operation: str) -> dict:
        return await request_json(
            self._session,
            "GET",
            self._base + path,
            operation=operation,
            headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json"},
        )

    async def profile(self, ha_id: str) -> tuple[dict, bytes]:
        """Retrieve keys and the provider's required IDDF ZIP, entirely in memory."""
        # IDs must originate from appliances(), never from an arbitrary supplied URL.
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", ha_id):
            msg = "invalid_response"
            raise CloudError(msg, "profile")
        keys = await self._json(
            f"/api/appliance/v2/appliances/{ha_id}/encryption-information", "keys"
        )
        archive = await request_bytes(
            self._session,
            "GET",
            f"{self._base}/api/iddf/v1/iddf/{ha_id}",
            operation="profile",
            limit=MAX_PROFILE_BYTES,
            headers={"Authorization": f"Bearer {self._token}"},
        )
        return keys, archive
