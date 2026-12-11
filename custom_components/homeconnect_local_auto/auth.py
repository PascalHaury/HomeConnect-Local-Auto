"""Native HA OAuth callbacks for independently authorized project clients."""

from __future__ import annotations

import math
import time
from typing import TYPE_CHECKING

from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.config_entry_oauth2_flow import LocalOAuth2ImplementationWithPkce

from .cloud import REGIONS, CloudError, request_json

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

# These read scopes require provider approval for the project's own client.
# No mobile-app client ID or secret is embedded or borrowed.
PROFILE_SCOPES = "IdentifyAppliance ReadAccount ReadOrigApi"
AUTH_LIFETIME = 600


class ProfileOAuthImplementation(LocalOAuth2ImplementationWithPkce):
    """Use HA's signed state/callback and PKCE, with bounded redacted token exchange."""

    def __init__(  # noqa: PLR0913
        self,
        hass: HomeAssistant,
        domain: str,
        client_id: str,
        client_secret: str = "",
        *,
        region: str = "EU",
        name: str = "HomeConnect-Local-Auto",
    ) -> None:
        api_base = REGIONS[region][0]
        super().__init__(
            hass,
            domain,
            client_id,
            f"{api_base}/security/oauth/authorize",
            f"{api_base}/security/oauth/token",
            client_secret=client_secret,
        )
        self._name = name
        self.started = time.monotonic()
        self._used = False
        self._redirect: str | None = None

    @property
    def name(self) -> str:
        return self._name

    @property
    def extra_authorize_data(self) -> dict:
        return {**super().extra_authorize_data, "scope": PROFILE_SCOPES, "prompt": "login"}

    async def async_generate_authorize_url(self, flow_id: str) -> str:
        self._redirect = self.redirect_uri
        return await super().async_generate_authorize_url(flow_id)

    async def async_resolve_external_data(self, external_data: dict) -> dict:
        if self._used or time.monotonic() - self.started > AUTH_LIFETIME:
            msg = "auth_expired"
            raise CloudError(msg, "token")
        state = external_data.get("state", {})
        if (
            not self._redirect
            or not isinstance(state, dict)
            or state.get("redirect_uri") != self._redirect
            or not isinstance(external_data.get("code"), str)
            or not external_data["code"]
        ):
            msg = "invalid_auth"
            raise CloudError(msg, "callback")
        self._used = True
        try:
            return await super().async_resolve_external_data(external_data)
        finally:
            self.code_verifier = ""

    async def _token_request(self, data: dict) -> dict:
        data = {**data, "client_id": self.client_id}
        if self.client_secret:
            data["client_secret"] = self.client_secret
        token = await request_json(
            async_get_clientsession(self.hass),
            "POST",
            self.token_url,
            operation="token",
            data=data,
        )
        if (
            not isinstance(token.get("access_token"), str)
            or not token["access_token"]
            or not isinstance(token.get("expires_in"), (int, float))
            or isinstance(token["expires_in"], bool)
            or not math.isfinite(token["expires_in"])
            or token["expires_in"] <= 0
            or str(token.get("token_type", "Bearer")).lower() != "bearer"
        ):
            msg = "invalid_response"
            raise CloudError(msg, "token")
        # Refresh tokens, ID tokens and account data are unnecessary for local operation.
        return {"access_token": token["access_token"], "expires_in": token["expires_in"]}
