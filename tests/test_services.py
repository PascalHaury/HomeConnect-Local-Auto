"""Regression tests for the integration's appliance services."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock

import pytest
from custom_components import homeconnect_local_auto

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


@pytest.mark.parametrize("when", ["start_in", "finish_in"])
async def test_relative_time_service_awaits_write(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    """A blocking service call must await the appliance command."""
    entity = AsyncMock()
    appliance = SimpleNamespace(
        entities={
            "BSH.Common.Option.StartInRelative": entity,
            "BSH.Common.Option.FinishInRelative": entity,
        }
    )
    entry = SimpleNamespace(runtime_data=SimpleNamespace(appliance=appliance))
    monkeypatch.setattr(
        homeconnect_local_auto, "get_config_entry_from_call", AsyncMock(return_value=entry)
    )

    await homeconnect_local_auto.async_setup(hass, {})
    await hass.services.async_call(
        "homeconnect_local_auto", f"set_{when}", {when: {"minutes": 2}}, blocking=True
    )
    entity.set_value.assert_awaited_once_with(120)
