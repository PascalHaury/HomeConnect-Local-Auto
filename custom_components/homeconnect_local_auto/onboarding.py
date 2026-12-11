"""Native account onboarding, isolated from the local appliance runtime."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.config_entries import SOURCE_IMPORT, ConfigFlow
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig

from . import auth
from .auth import AUTH_LIFETIME, DeviceAuthorization
from .cloud import CloudError, ProfileClient
from .const import CONF_APPLIANCE_INFO, CONF_DESCRIPTION_FILENAME, CONF_FEATURE_FILENAME, DOMAIN
from .profiles import native_profile
from .storage import remove_native_profile, write_native_profile

if TYPE_CHECKING:
    from collections.abc import Callable

    from homeassistant.config_entries import ConfigFlowResult

    from .profiles import ProfileData

DOWNLOAD_BUDGET = 120
MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024


class NativeOnboarding(ConfigFlow):
    """Use HA progress steps and normal provider account login."""

    DOMAIN = DOMAIN

    def __init__(self) -> None:
        super().__init__()
        self._region = "EU"
        self._authorization: DeviceAuthorization | None = None
        self._auth_task: asyncio.Task | None = None
        self._login_display: dict[str, str] = {}
        self._access_token = ""
        self._native = False
        self._closed = False
        self._expiry_cancel: Callable[[], None] | None = None
        self._download_task: asyncio.Task | None = None
        self._pending_appliances: list[str] = []
        self._profile_failures = 0
        self._last_cloud_error: str | None = None
        self._native_abort_reason = "invalid_response"
        self._configured = 0
        self._discovered_id: str | None = None
        self._discovered_host: str | None = None

    @callback
    def async_remove(self) -> None:
        """Cancel flow-owned work and discard profiles/secrets on completion or cancellation."""
        self._closed = True
        if self._download_task is not None and not self._download_task.done():
            self._download_task.cancel()
        self._download_task = None
        if self._auth_task is not None and not self._auth_task.done():
            self._auth_task.cancel()
        self._auth_task = None
        if self._expiry_cancel:
            self._expiry_cancel()
            self._expiry_cancel = None
        self._drop_auth()
        self.appliances = {}
        self._pending_appliances.clear()
        # A completed result can still reference this mapping while HA builds its entry.
        self.data = {}

    @callback
    def _drop_auth(self) -> None:
        if self._authorization:
            self._authorization.clear()
        self._authorization = None
        self._access_token = ""
        self._login_display = {}

    async def async_step_login(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Start the EU workflow verified by the project's private production PoC."""
        errors = {}
        if user_input is not None:
            if not auth.PROJECT_CLIENT_ID:
                errors["base"] = "native_login_unavailable"
            else:
                self._native = True
                self._discovered_id = self.unique_id
                self._discovered_host = self.data.get(CONF_HOST)
                authorization = DeviceAuthorization(async_get_clientsession(self.hass))
                self._authorization = authorization
                try:
                    self._login_display = await authorization.start()
                except CloudError as error:
                    self._drop_auth()
                    return self.async_abort(reason=error.reason)
                if self._closed:
                    self._drop_auth()
                    return self.async_abort(reason="auth_cancelled")

                @callback
                def expire(_now: Any) -> None:
                    if not self._closed:
                        self.hass.config_entries.flow.async_abort(self.flow_id)

                self._expiry_cancel = async_call_later(self.hass, AUTH_LIFETIME, expire)
                return await self.async_step_device_auth()
        return self.async_show_form(
            step_id="login",
            data_schema=vol.Schema({}),
            errors=errors,
        )

    async def _poll_authorization(self) -> None:
        try:
            self._access_token = await self._authorization.poll()
        except CloudError as error:
            self._last_cloud_error = error.reason
        finally:
            if self._authorization:
                self._authorization.clear()
            self._authorization = None

    async def async_step_device_auth(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Display provider URL and code while an owned task polls automatically."""
        if self._auth_task is None:
            self._auth_task = self.hass.async_create_task(
                self._poll_authorization(), f"{DOMAIN} device authorization"
            )
        if not self._auth_task.done():
            return self.async_show_progress(
                step_id="device_auth",
                progress_action="authorize_device",
                description_placeholders=self._login_display,
                progress_task=self._auth_task,
            )
        self._auth_task.result()
        self._login_display = {}
        if self._last_cloud_error:
            self._native_abort_reason = self._last_cloud_error
            return self.async_show_progress_done(next_step_id="native_error")
        return self.async_show_progress_done(next_step_id="creation")

    async def _download_profiles(self) -> dict[str, ProfileData]:
        profiles = {}
        downloaded_bytes = 0
        client = None
        try:
            async with asyncio.timeout(DOWNLOAD_BUDGET):
                client = ProfileClient(
                    async_get_clientsession(self.hass), self._region, self._access_token
                )
                self._access_token = ""
                appliances = await client.appliances()
                for metadata in appliances:
                    ha_id = metadata["haId"]
                    existing = self.hass.config_entries.async_entry_for_domain_unique_id(
                        DOMAIN, ha_id
                    )
                    if self.reauth_entry:
                        if ha_id != self.reauth_entry.unique_id:
                            continue
                    elif existing:
                        continue
                    try:
                        keys, archive = await client.profile(ha_id)
                        profile = await self.hass.async_add_executor_job(
                            native_profile, metadata, keys, archive
                        )
                        downloaded_bytes += len(profile["device_description"]) + len(
                            profile["feature_mapping"]
                        )
                        if downloaded_bytes > MAX_DOWNLOAD_BYTES:
                            self._profile_failures += 1
                            self._last_cloud_error = "invalid_profile"
                            break
                        profiles[ha_id] = profile
                    except CloudError as error:
                        self._profile_failures += 1
                        self._last_cloud_error = error.reason
                        # Do not hammer an unauthorized, denied, or throttled endpoint.
                        if error.reason in ("invalid_auth", "permission_denied", "rate_limited"):
                            break
        except TimeoutError:
            self._profile_failures += 1
            self._last_cloud_error = "cloud_timeout"
        except CloudError as error:
            self._last_cloud_error = error.reason
        finally:
            if client:
                client.clear()
            self._drop_auth()
        return profiles

    async def async_step_creation(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Show native progress while bounded cloud work runs in a flow-owned task."""
        if self._download_task is None:
            self._download_task = self.hass.async_create_task(
                self._download_profiles(), f"{DOMAIN} profile onboarding"
            )
        if not self._download_task.done():
            return self.async_show_progress(
                step_id="creation",
                progress_action="download_profiles",
                progress_task=self._download_task,
            )
        self.appliances = self._download_task.result()
        if self._closed:
            self.appliances.clear()
            return self.async_abort(reason="auth_cancelled")
        if not self.appliances:
            self._native_abort_reason = self._last_cloud_error or "no_new_appliances"
            return self.async_show_progress_done(next_step_id="native_error")
        return self.async_show_progress_done(next_step_id="cloud_devices")

    async def async_step_native_error(self, data: None = None) -> ConfigFlowResult:
        """Exit the progress step before reporting an onboarding failure."""
        return self.async_abort(reason=self._native_abort_reason)

    async def async_step_cloud_devices(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Select multiple retrieved appliances, or refresh the exact reauth target."""
        if self.reauth_entry:
            self._pending_appliances = [self.reauth_entry.unique_id]
            return await self._async_next_appliance()
        if user_input is not None:
            selected = user_input["appliances"]
            if (
                not selected
                or len(selected) != len(set(selected))
                or any(ha_id not in self.appliances for ha_id in selected)
            ):
                return self.async_abort(reason="invalid_profile")
            self._pending_appliances = list(selected)
            return await self._async_next_appliance()
        return self.async_show_form(
            step_id="cloud_devices",
            data_schema=vol.Schema(
                {
                    vol.Required("appliances"): SelectSelector(
                        SelectSelectorConfig(
                            multiple=True,
                            options=[
                                {
                                    "value": ha_id,
                                    "label": (
                                        f"{profile['info']['brand']} {profile['info']['type']} "
                                        f"({profile['info']['vib']})"
                                    ),
                                }
                                for ha_id, profile in self.appliances.items()
                            ],
                        )
                    ),
                }
            ),
            description_placeholders={"failed": str(self._profile_failures)},
        )

    async def _async_next_appliance(self) -> ConfigFlowResult:
        while self._pending_appliances:
            ha_id = self._pending_appliances.pop(0)
            existing = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, ha_id)
            if existing and not self.reauth_entry:
                continue
            await self.async_set_unique_id(ha_id)
            self.data = {}
            if ha_id == self._discovered_id and self._discovered_host:
                self.data[CONF_HOST] = self._discovered_host
            return await self.async_step_set_data()
        return self.async_abort(
            reason="onboarding_complete",
            description_placeholders={
                "configured": str(self._configured),
                "failed": str(self._profile_failures),
            },
        )

    async def async_step_native_host(self, user_input: dict | None = None) -> ConfigFlowResult:
        """Let one offline appliance be deferred without losing the rest of the batch."""
        errors = dict(self.errors)
        if user_input is not None:
            if user_input.get("skip"):
                self._profile_failures += 1
                self.appliances.pop(self.unique_id, None)
                return await self._async_next_appliance()
            if user_input.get("add_when_available"):
                self.data[CONF_APPLIANCE_INFO] = {
                    field: self.appliances[self.unique_id]["info"][field]
                    for field in ("brand", "type", "vib", "mac")
                    if field in self.appliances[self.unique_id]["info"]
                }
                # Preserve the authenticated haId as a stable offline entity seed.
                self.data[CONF_APPLIANCE_INFO]["deviceID"] = self.unique_id
                return await self.async_step_create_entry(self.data)
            if user_input.get(CONF_HOST):
                return await self.async_step_host({CONF_HOST: user_input[CONF_HOST]})
            errors["base"] = "cannot_connect"
        return self.async_show_form(
            step_id="native_host",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_HOST): str,
                    vol.Optional("add_when_available", default=False): bool,
                    vol.Optional("skip", default=False): bool,
                }
            ),
            errors=errors,
        )

    async def _async_native_entry(self, data: dict) -> ConfigFlowResult:
        """Create additional appliance entries through HA's supported flow manager."""
        if self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, self.unique_id):
            self._profile_failures += 1
            await self._async_discard_native_files(data)
            self.appliances.pop(self.unique_id, None)
            return await self._async_next_appliance()
        if not self._pending_appliances:
            return self.async_create_entry(
                title=data[CONF_NAME],
                data=dict(data),
                description="native_complete",
                description_placeholders={
                    "configured": str(self._configured + 1),
                    "failed": str(self._profile_failures),
                },
            )
        ha_id = self.unique_id
        # HA aborts peer flows when an entry with their unique ID is created.
        # Release this parent reservation before the child owns that appliance.
        await self.async_set_unique_id(None)
        result = await self.hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_IMPORT},
            data={"unique_id": ha_id, "entry_data": dict(data)},
        )
        if result["type"] is FlowResultType.CREATE_ENTRY:
            self._configured += 1
        else:
            # A competing setup can finish after local validation. Its entry must
            # survive, while this flow's fresh unreferenced pair is rolled back.
            self._profile_failures += 1
            await self._async_discard_native_files(data)
        self.appliances.pop(ha_id, None)
        return await self._async_next_appliance()

    async def _async_discard_native_files(self, data: dict) -> None:
        await self.hass.async_add_executor_job(
            remove_native_profile,
            Path(self.hass.config.path(".storage", DOMAIN)),
            data[CONF_DESCRIPTION_FILENAME],
            data[CONF_FEATURE_FILENAME],
        )

    async def _async_store_native_profile(self) -> ConfigFlowResult:
        """Commit a fresh pair before creating an entry; cancellation leaves no orphan files."""
        root = Path(self.hass.config.path(".storage", DOMAIN))
        names = (self.data[CONF_DESCRIPTION_FILENAME], self.data[CONF_FEATURE_FILENAME])
        profile = self.appliances[self.unique_id]
        job = self.hass.async_add_executor_job(
            write_native_profile,
            root,
            *names,
            profile["device_description"],
            profile["feature_mapping"],
        )
        try:
            await asyncio.shield(job)
        except asyncio.CancelledError:
            try:
                await job
            except (OSError, ValueError):
                # The writer rolled back its own work or never owned the directory.
                pass
            else:
                await self.hass.async_add_executor_job(remove_native_profile, root, *names)
            raise
        except (OSError, ValueError):
            self._profile_failures += 1
            self.appliances.pop(self.unique_id, None)
            return await self._async_next_appliance()
        if self._closed:
            await self.hass.async_add_executor_job(remove_native_profile, root, *names)
            return self.async_abort(reason="auth_cancelled")
        return await self._async_native_entry(self.data)

    async def async_step_import(self, user_input: dict) -> ConfigFlowResult:
        """Finish a validated native child entry; never import the original integration."""
        await self.async_set_unique_id(user_input["unique_id"], raise_on_progress=False)
        self._abort_if_unique_id_configured()
        data = user_input["entry_data"]
        return self.async_create_entry(title=data[CONF_NAME], data=data)
