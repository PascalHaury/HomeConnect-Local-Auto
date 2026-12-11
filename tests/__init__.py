"""Tests init."""

from __future__ import annotations

from typing import TYPE_CHECKING, Self
from unittest.mock import AsyncMock

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeconnect_websocket import DeviceDescription
    from pytest_homeassistant_custom_component.common import MockConfigEntry


class MockAppliance:
    """Mock Appliance for config flow."""

    def __init__(self, info: dict) -> None:
        self.info = info
        self._connect = AsyncMock()
        self._close = AsyncMock()
        self.connected = False

    def __call__(
        self,
        description: DeviceDescription,
        host: str,
        app_name: str,
        app_id: str,
        psk64: str,
        iv64: str | None = None,
    ) -> Self:
        self.description = description
        self.host = host
        self.app_name = app_name
        self.app_id = app_id
        self.psk64 = psk64
        self.iv64 = iv64
        return self

    async def connect(self) -> None:
        await self._connect()
        self.connected = True

    async def close(self) -> None:
        self.connected = False
        await self._close()


async def setup_config_entry(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
) -> bool:
    """Do setup of a MockConfigEntry."""
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return result
