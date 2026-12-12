"""Config flow."""

from __future__ import annotations

import json
import logging
import random
import re
import secrets
from ipaddress import ip_address
from pathlib import Path
from typing import TYPE_CHECKING, Any
from zipfile import BadZipFile, ZipFile

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from aiohttp import ClientError
from homeassistant.components import zeroconf
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.config_entries import SOURCE_IGNORE, SOURCE_USER, ConfigEntryState
from homeassistant.const import (
    CONF_DEVICE,
    CONF_DEVICE_ID,
    CONF_HOST,
    CONF_MODE,
    CONF_NAME,
)
from homeassistant.helpers.selector import (
    FileSelector,
    FileSelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
)
from homeassistant.helpers.storage import STORAGE_DIR
from homeconnect_websocket import (
    AuthenticationError,
    ParserError,
    parse_device_description,
)
from homeconnect_websocket.errors import HomeConnectError
from zeroconf import BadTypeInNameException, DNSPointer, IPVersion, current_time_millis
from zeroconf.asyncio import AsyncServiceInfo

from . import HC_KEY, HCConfig
from .connection import LocalAppliance as HomeAppliance
from .const import (
    CONF_AES_IV,
    CONF_APPLIANCE_INFO,
    CONF_DESCRIPTION_FILENAME,
    CONF_FEATURE_FILENAME,
    CONF_FILE,
    CONF_MANUAL_HOST,
    CONF_PSK,
    DOMAIN,
)
from .observability import lifecycle
from .onboarding import NativeOnboarding
from .profiles import ProfileData as ProfileFileEntry
from .storage import profile_path

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigFlowResult
    from homeassistant.core import HomeAssistant
    from homeassistant.data_entry_flow import FlowResult
    from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

    from . import HCConfigEntry

_LOGGER = logging.getLogger(__name__)
HOME_CONNECT_SERVICE = "_homeconnect._tcp.local."
MAX_ARCHIVE_MEMBERS = 512
MAX_PROFILE_BYTES = 64 * 1024 * 1024
APPLIANCE_INFO_FIELDS = (
    "brand",
    "type",
    "model",
    "vib",
    "swVersion",
    "hwVersion",
    "deviceID",
    "mac",
    "version",
    "revision",
)

CONFIG_FILE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_FILE): FileSelector(config=FileSelectorConfig(accept=".zip")),
    }
)
CONFIG_HOST_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): cv.string,
    }
)


def _valid_host(host: str) -> bool:
    """Accept an address or hostname without a scheme, port or path."""
    if ":" not in host:
        return bool(re.fullmatch(r"[A-Za-z0-9._-]{1,253}", host))
    try:
        ip_address(host)
    except ValueError:
        return False
    return True


def _cached_appliance_host(hass: HomeAssistant, appliance_id: str) -> str | None:
    """Use Home Assistant's existing mDNS cache without sending discovery queries."""
    if zeroconf.DOMAIN not in hass.config.components:
        return None

    instance = zeroconf.async_get_async_zeroconf(hass).zeroconf
    now = current_time_millis()
    appliance_key = appliance_id.encode()
    matches = set()
    for record in instance.cache.entries_with_name(HOME_CONNECT_SERVICE):
        if not isinstance(record, DNSPointer) or record.is_expired(now):
            continue
        try:
            service = AsyncServiceInfo(HOME_CONNECT_SERVICE, record.alias)
        except BadTypeInNameException:
            continue
        if (
            not service.load_from_cache(instance, now)
            or service.properties.get(b"id") != appliance_key
        ):
            continue
        for address in service.ip_addresses_by_version(IPVersion.All):
            if not (address.is_link_local or address.is_unspecified or address.is_multicast):
                matches.add(str(address))
                break
    return matches.pop() if len(matches) == 1 else None


def _process_zip_file(config_path: Path) -> dict[str, ProfileFileEntry]:
    """Process uploaded zip file."""
    appliances = {}
    if config_path.stat().st_size > MAX_PROFILE_BYTES:
        msg = "Profile archive is too large"
        raise ValueError(msg)
    with ZipFile(config_path) as profile_file:
        files = profile_file.infolist()
        if (
            len(files) > MAX_ARCHIVE_MEMBERS
            or sum(file.file_size for file in files) > MAX_PROFILE_BYTES
            or len({file.filename for file in files}) != len(files)
        ):
            msg = "Invalid profile archive contents"
            raise ValueError(msg)
        for file in files:
            if not file.filename.endswith(".json"):
                continue
            with profile_file.open(file) as metadata:
                appliance_info = json.load(metadata)
            if not isinstance(appliance_info, dict):
                msg = "Invalid appliance metadata"
                raise TypeError(msg)
            appliance_id = appliance_info["haId"]
            if not isinstance(appliance_id, str) or not appliance_id or appliance_id in appliances:
                msg = "Invalid appliance ID in profile archive"
                raise ValueError(msg)
            appliances[appliance_id] = ProfileFileEntry(
                info=appliance_info,
                device_description=profile_file.read(appliance_info["deviceDescriptionFileName"]),
                feature_mapping=profile_file.read(appliance_info["featureMappingFileName"]),
            )
    return appliances


def process_profile_file(hass: HomeAssistant, uploaded_file_id: str) -> dict[str, ProfileFileEntry]:
    """Process uploaded profile file."""
    with process_uploaded_file(hass, uploaded_file_id) as config_path:
        if config_path.suffix == ".zip":
            return _process_zip_file(config_path)
        msg = "Unexpected profile file suffix: %s"
        raise ValueError(msg, config_path.name)


def write_file(storage_dir: Path, name: str, file: bytes) -> None:
    """Write file."""
    path = profile_path(storage_dir, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        f.write(file)


class HomeConnectConfigFlow(NativeOnboarding, domain=DOMAIN):
    """HomeConnect Config flow."""

    VERSION = 2

    def __init__(self) -> None:
        super().__init__()
        self.errors = {}
        self.data = {}
        self.appliances: dict[str, ProfileFileEntry] = {}
        self.reauth_entry: HCConfigEntry = None
        self.global_config: HCConfig | None = None

    def _set_encryption_keys(self, appliance_info: dict) -> None:
        self.data[CONF_MODE] = appliance_info["connectionType"]
        if self.data[CONF_MODE] == "TLS":
            if CONF_HOST not in self.data:
                self.data[CONF_HOST] = (
                    f"{appliance_info['brand']}-{appliance_info['type']}-{appliance_info['haId']}"
                )
                _LOGGER.debug("Using inferred local hostname")
            self.data[CONF_PSK] = appliance_info["key"]
        elif self.data[CONF_MODE] == "AES":
            if CONF_HOST not in self.data:
                self.data[CONF_HOST] = appliance_info["haId"]
                _LOGGER.debug("Using inferred local hostname")
            self.data[CONF_PSK] = appliance_info["key"]
            self.data[CONF_AES_IV] = appliance_info["iv"]
        else:
            msg = "Unsupported appliance encryption mode"
            raise ValueError(msg)
        if not isinstance(self.data[CONF_PSK], str) or not self.data[CONF_PSK]:
            msg = "Missing appliance communication key"
            raise ValueError(msg)

        if self.global_config:
            if self.global_config.override_host is not None:
                # Dev mode host override
                self.data[CONF_HOST] = self.global_config.override_host
                self.data[CONF_MANUAL_HOST] = True
                _LOGGER.info("Using development host override")
            if self.global_config.override_psk is not None:
                # Dev mode psk override
                self.data[CONF_PSK] = self.global_config.override_psk
                self.data[CONF_MODE] = "TLS"
                self.data[CONF_AES_IV] = None
                _LOGGER.info("PSK override")

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Handle a flow initialized by the user."""
        _LOGGER.debug("Config flow initialized by user")
        self.global_config = self.hass.data.get(HC_KEY)
        if self.source == SOURCE_USER and not self.context.get("show_advanced_options"):
            return await self.async_step_login()
        return self.async_show_menu(step_id="user", menu_options=["login", "upload"])

    async def async_step_upload(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Handle profile file upload."""
        if user_input is not None:
            _LOGGER.debug("Got Profile file")
            try:
                self.appliances = await self.hass.async_add_executor_job(
                    process_profile_file, self.hass, user_input[CONF_FILE]
                )
                _LOGGER.debug("Found %s Appliances in Profile file", len(self.appliances))

            except ParserError:
                return self.async_abort(
                    reason="profile_file_parser_error",
                    description_placeholders={
                        "error": "invalid device description or feature mapping"
                    },
                )
            except (BadZipFile, OSError, LookupError, TypeError, ValueError, RuntimeError):
                return self.async_abort(reason="invalid_profile_file")

            if not self.errors:
                if self.unique_id:
                    return await self.async_step_set_data()
                return await self.async_step_device_select()

        return self.async_show_form(
            step_id="upload", data_schema=CONFIG_FILE_SCHEMA, errors=self.errors
        )

    async def async_step_device_select(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle device selection."""
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_DEVICE])
            return await self.async_step_set_data()

        appliance_options: list[SelectOptionDict] = []
        try:
            for appliance_id, appliance_info in self.appliances.items():
                existing_entry = self.hass.config_entries.async_entry_for_domain_unique_id(
                    self.handler, appliance_id
                )

                if not existing_entry or existing_entry.source == SOURCE_IGNORE:
                    brand = appliance_info["info"]["brand"]
                    appliance_type = appliance_info["info"]["type"]
                    vib = appliance_info["info"]["vib"]
                    appliance_name = f"{brand} {appliance_type} ({vib})"
                    appliance_options.append(
                        SelectOptionDict(
                            value=appliance_id,
                            label=appliance_name,
                        )
                    )
                else:
                    _LOGGER.debug("Found Setup Appliance %s", appliance_info["info"]["vib"])
        except KeyError:
            return self.async_abort(reason="invalid_profile_file")
        if len(appliance_options) == 0:
            _LOGGER.debug("No Appliances left to setup")
            return self.async_abort(reason="all_setup")
        if len(appliance_options) == 1:
            _LOGGER.debug("Only one Appliances left to setup")
            await self.async_set_unique_id(appliance_options[0]["value"])
            return await self.async_step_set_data()
        _LOGGER.debug("Found %s Appliances not setup", len(appliance_options))
        schema = vol.Schema(
            {
                vol.Required(CONF_DEVICE): SelectSelector(
                    SelectSelectorConfig(options=appliance_options, sort=True)
                )
            }
        )
        return self.async_show_form(step_id="device_select", data_schema=schema, errors=self.errors)

    async def async_step_test_connection(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Test connection with Appliance."""
        _LOGGER.debug("Testing connection to %s Appliance", self.data[CONF_MODE])
        self.errors = {}

        appliance_profile = self.appliances[self.unique_id]
        try:
            device_description = await self.hass.async_add_executor_job(
                parse_device_description,
                appliance_profile["device_description"],
                appliance_profile["feature_mapping"],
            )
            appliance = HomeAppliance(
                description=device_description,
                host=self.data[CONF_HOST],
                app_name="Homeassistant",
                app_id=self.data[CONF_DEVICE_ID],
                psk64=self.data[CONF_PSK],
                iv64=self.data.get(CONF_AES_IV),
            )
        except ParserError:
            return self.async_abort(
                reason="profile_file_parser_error",
                description_placeholders={"error": "invalid device description or feature mapping"},
            )
        except (LookupError, TypeError, ValueError):
            return self.async_abort(reason="invalid_profile_file")

        try:
            await appliance.connect()
            if appliance.connected:
                self.data[CONF_APPLIANCE_INFO] = {
                    field: appliance.info[field]
                    for field in APPLIANCE_INFO_FIELDS
                    if field in appliance.info
                }
                if self._native:
                    self.data[CONF_APPLIANCE_INFO]["deviceID"] = self.unique_id
            else:
                self.errors["base"] = "cannot_connect"
        except AuthenticationError:
            if self.data[CONF_MODE] != "TLS":
                return self.async_abort(reason="auth_failed")
            self.errors["base"] = "cannot_connect"
        except (ClientError, HomeConnectError, OSError, LookupError, TypeError, ValueError):
            self.errors["base"] = "cannot_connect"
        finally:
            await appliance.close()
        if self.errors:
            _LOGGER.debug("Connection error, showing host step")
            if self._native:
                return await self.async_step_native_host()
            return await self.async_step_host()
        _LOGGER.debug("config vaild, adding config entry")
        return await self.async_step_create_entry(self.data)

    async def async_step_host(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Handle Host setting."""
        if user_input is not None:
            self.data[CONF_MANUAL_HOST] = True
            self.data[CONF_HOST] = user_input[CONF_HOST]
            _LOGGER.debug("Using manually configured local address")
            return await self.async_step_test_connection()

        schema = self.add_suggested_values_to_schema(
            CONFIG_HOST_SCHEMA, {CONF_HOST: self.data[CONF_HOST]}
        )
        return self.async_show_form(
            step_id="host",
            data_schema=schema,
            errors=self.errors,
            description_placeholders={CONF_HOST: self.data[CONF_HOST]},
        )

    async def async_step_create_entry(self, data: dict) -> ConfigFlowResult:
        """Create an config entry or update existing entry for reauth."""
        if self._closed:
            return self.async_abort(reason="auth_cancelled")
        if self.reauth_entry:
            return self.async_update_reload_and_abort(
                self.reauth_entry,
                data_updates={
                    CONF_HOST: data[CONF_HOST],
                    CONF_MANUAL_HOST: data.get(
                        CONF_MANUAL_HOST, self.reauth_entry.data.get(CONF_MANUAL_HOST, False)
                    ),
                    CONF_MODE: data[CONF_MODE],
                    CONF_PSK: data[CONF_PSK],
                    CONF_AES_IV: data.get(CONF_AES_IV),
                },
            )
        if self._native:
            return await self._async_store_native_profile()
        storage_dir = Path(self.hass.config.path(STORAGE_DIR, DOMAIN))
        try:
            await self.hass.async_add_executor_job(
                write_file,
                storage_dir,
                self.data[CONF_DESCRIPTION_FILENAME],
                self.appliances[self.unique_id]["device_description"],
            )
            await self.hass.async_add_executor_job(
                write_file,
                storage_dir,
                self.data[CONF_FEATURE_FILENAME],
                self.appliances[self.unique_id]["feature_mapping"],
            )
        except OSError:
            _LOGGER.debug("Could not store profile files")
            return self.async_abort(reason="failed_to_write_profile_file")

        return self.async_create_entry(title=data[CONF_NAME], data=data)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the local address without replacing the appliance profile."""
        entry = self._get_reconfigure_entry()
        errors = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            if _valid_host(host):
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={CONF_HOST: host, CONF_MANUAL_HOST: True},
                    reload_even_if_entry_is_unchanged=False,
                )
            errors[CONF_HOST] = "invalid_host"

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                CONFIG_HOST_SCHEMA, {CONF_HOST: entry.data[CONF_HOST]}
            ),
            errors=errors,
        )

    async def async_step_reauth(self, user_input: dict[str, Any]) -> ConfigFlowResult:
        """Reauth flow initialized."""
        _LOGGER.debug("Reauth flow initialized")
        self.reauth_entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        self.data[CONF_HOST] = self.reauth_entry.data[CONF_HOST]
        return await self.async_step_user()

    async def async_step_set_data(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm reauth dialog."""
        if self.unique_id not in self.appliances:
            return self.async_abort(reason="appliance_not_in_profile_file")

        appliance = self.appliances[self.unique_id]
        try:
            appliance_info = appliance["info"]

            self.data[CONF_DEVICE_ID] = (
                self.reauth_entry.data[CONF_DEVICE_ID]
                if self.reauth_entry
                else (secrets.token_hex(16) if self._native else random.randbytes(4).hex())  # noqa: S311
            )
            self.data[CONF_NAME] = f"{appliance_info['brand']} {appliance_info['type']}"
            self.data[CONF_DESCRIPTION_FILENAME] = (
                self.data[CONF_DEVICE_ID] + "/DeviceDescription.xml"
            )
            self.data[CONF_FEATURE_FILENAME] = self.data[CONF_DEVICE_ID] + "/FeatureMapping.xml"
            if CONF_HOST not in self.data and (
                host := _cached_appliance_host(self.hass, self.unique_id)
            ):
                self.data[CONF_HOST] = host
            self._set_encryption_keys(appliance_info)
        except (KeyError, ValueError):
            return self.async_abort(reason="invalid_profile_file")

        return await self.async_step_test_connection()

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> FlowResult:
        try:
            _LOGGER.debug("Discovered local appliance")
            await self.async_set_unique_id(discovery_info.properties["id"])
            config_entry = self.hass.config_entries.async_entry_for_domain_unique_id(
                self.handler, self.unique_id
            )
            if config_entry:
                self._offer_discovered_endpoint(config_entry, discovery_info)
            self._abort_if_unique_id_configured()
            self.data[CONF_HOST] = str(discovery_info.ip_address)
            self.data[CONF_NAME] = (
                f"{discovery_info.properties['brand']} {discovery_info.properties['type']}"
            )

            self.context.update(
                {
                    "title_placeholders": {"name": discovery_info.name.split(".")[0]},
                }
            )

            return await self.async_step_user()
        except KeyError:
            return self.async_abort(reason="invalid_discovery_info")

    def _offer_discovered_endpoint(
        self, entry: HCConfigEntry, discovery: ZeroconfServiceInfo
    ) -> None:
        """Send matching discovery to the active worker as recovery input."""
        runtime = getattr(entry, "runtime_data", None)
        coordinator = (
            runtime.coordinator
            if runtime is not None and entry.state is ConfigEntryState.LOADED
            else None
        )
        addresses = (discovery.ip_address, *discovery.ip_addresses)
        stored_host = entry.data.get(CONF_HOST, "")
        if entry.state is ConfigEntryState.SETUP_RETRY:
            decision = "setup_retry_reload_requested"
        elif entry.data.get(CONF_MANUAL_HOST, False):
            decision = "manual_host_preserved"
        elif coordinator is not None:
            decision = coordinator.consider_discovery(addresses)
        elif stored_host == str(discovery.ip_address):
            decision = "unchanged"
        else:
            decision = "no_running_coordinator"
        lifecycle(self.hass, entry.entry_id).discovery(
            stored_host=stored_host,
            advertised_host=str(discovery.ip_address),
            advertised_hosts=[str(address) for address in addresses],
            decision=decision,
            connected=coordinator.connected if coordinator is not None else None,
        )
