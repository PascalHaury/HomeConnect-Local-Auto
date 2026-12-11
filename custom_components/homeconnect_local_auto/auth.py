"""Transient, secretless Home Connect Device Flow authorization."""

from __future__ import annotations

import asyncio
import math
import time
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from .cloud import REGIONS, CloudError, request_json

try:
    # Private development builds only, until provider distribution approval.
    from ._project_client import PROJECT_CLIENT_ID
except ImportError:
    PROJECT_CLIENT_ID = ""

if TYPE_CHECKING:
    from aiohttp import ClientSession

PROFILE_SCOPES = "IdentifyAppliance Monitor"
AUTH_LIFETIME = 600


def _positive_number(value: object) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value) and value > 0
    except OverflowError:
        return False


def _verification_uri(value: object) -> bool:
    if not isinstance(value, str) or not value or len(value) > 4096:
        return False
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and not parsed.username
            and not parsed.password
            and not any(char.isspace() or char in "[]()<>\\" for char in value)
        )
    except ValueError:
        return False


class DeviceAuthorization:
    """One flow owns the device code; no token, account claim or refresh state is stored."""

    def __init__(self, session: ClientSession) -> None:
        self._session = session
        self._base = REGIONS["EU"][0]
        self._device_code = ""
        self._deadline = 0.0
        self._interval = 5.0
        self._polling = False

    def clear(self) -> None:
        """Discard transient authorization state on success, failure and cancellation."""
        self._device_code = ""

    async def start(self) -> dict[str, str]:
        """Request a device code without inherited bearer or client-secret authentication."""
        started = time.monotonic()
        result = await request_json(
            self._session,
            "POST",
            self._base + "/security/oauth/device_authorization",
            operation="authorization",
            oauth=True,
            headers={"Accept": "application/json"},
            data={"client_id": PROJECT_CLIENT_ID, "scope": PROFILE_SCOPES},
        )
        interval = result.get("interval", 5)
        if (
            not isinstance(result.get("device_code"), str)
            or not 1 <= len(result["device_code"]) <= 4096
            or not isinstance(result.get("user_code"), str)
            or not 1 <= len(result["user_code"]) <= 128
            or not _verification_uri(result.get("verification_uri"))
            or not _positive_number(result.get("expires_in"))
            or not _positive_number(interval)
            or (
                "verification_uri_complete" in result
                and not _verification_uri(result["verification_uri_complete"])
            )
        ):
            msg = "invalid_response"
            raise CloudError(msg, "authorization")
        self._device_code = result["device_code"]
        self._deadline = started + min(result["expires_in"], AUTH_LIFETIME)
        self._interval = interval
        return {
            "verification_uri": result["verification_uri"],
            "user_code": result["user_code"],
        }

    async def poll(self) -> str:
        """Poll at provider intervals, backing off on slow_down and connection timeout."""
        if self._polling:
            msg = "auth_expired"
            raise CloudError(msg, "token")
        if not self._device_code or self._deadline <= time.monotonic():
            self.clear()
            msg = "auth_expired"
            raise CloudError(msg, "token")
        self._polling = True
        try:
            async with asyncio.timeout(max(0, self._deadline - time.monotonic())):
                while True:
                    await asyncio.sleep(self._interval)
                    if time.monotonic() >= self._deadline:
                        msg = "auth_expired"
                        raise CloudError(msg, "token")
                    try:
                        token = await request_json(
                            self._session,
                            "POST",
                            self._base + "/security/oauth/token",
                            operation="token",
                            oauth=True,
                            headers={"Accept": "application/json"},
                            data={
                                "grant_type": "device_code",
                                "device_code": self._device_code,
                                "client_id": PROJECT_CLIENT_ID,
                            },
                        )
                    except CloudError as error:
                        if error.reason == "authorization_pending":
                            continue
                        if error.reason == "slow_down":
                            self._interval += 5
                            continue
                        if error.reason == "cloud_timeout":
                            self._interval *= 2
                            continue
                        raise
                    if (
                        not isinstance(token.get("access_token"), str)
                        or not token["access_token"]
                        or not _positive_number(token.get("expires_in"))
                        or str(token.get("token_type", "Bearer")).lower() != "bearer"
                        or (
                            "scope" in token
                            and (
                                not isinstance(token["scope"], str)
                                or not set(PROFILE_SCOPES.split()) <= set(token["scope"].split())
                            )
                        )
                    ):
                        msg = "invalid_response"
                        raise CloudError(msg, "token")
                    return token["access_token"]
        except TimeoutError:
            msg = "auth_expired"
            raise CloudError(msg, "token") from None
        finally:
            self.clear()
