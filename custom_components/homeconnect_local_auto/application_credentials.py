"""Optional owner provisioning for a provider-approved project OAuth client."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .auth import ProfileOAuthImplementation

if TYPE_CHECKING:
    from homeassistant.components.application_credentials import ClientCredential
    from homeassistant.core import HomeAssistant


async def async_get_auth_implementation(
    hass: HomeAssistant,
    auth_domain: str,
    credential: ClientCredential,
) -> ProfileOAuthImplementation:
    """Use native HA credential storage; ordinary setup never asks users to register apps."""
    return ProfileOAuthImplementation(
        hass,
        auth_domain,
        credential.client_id,
        credential.client_secret,
        name=credential.name or "HomeConnect-Local-Auto",
    )


async def async_get_description_placeholders(hass: HomeAssistant) -> dict[str, str]:  # noqa: ARG001
    """Link owner provisioning to this project's exact permission requirements."""
    return {
        "more_info_url": "https://github.com/PascalHaury/HomeConnect-Local-Auto/blob/dev/docs/native-onboarding.md"
    }
