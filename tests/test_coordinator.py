"""Regression tests for the per-appliance connection worker."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, Mock

from custom_components.homeconnect_local_auto import coordinator
from homeconnect_websocket import ConnectionFailedError

from .const import CONFIG_ENTRIES, DEVICE_DESCRIPTION

if TYPE_CHECKING:
    import pytest
    from homeassistant.core import HomeAssistant


async def test_failed_attempt_yields_before_retry(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An immediate connection refusal cannot spin in the worker."""
    appliance = Mock(
        info=DEVICE_DESCRIPTION["info"],
        connect=AsyncMock(
            side_effect=[ConnectionFailedError, ConnectionFailedError, asyncio.CancelledError]
        ),
        close=AsyncMock(),
        disconnect=AsyncMock(),
    )
    monkeypatch.setattr(coordinator, "HomeAppliance", Mock(return_value=appliance))
    worker = coordinator.HomeConnectCoordinator(hass, CONFIG_ENTRIES[0], DEVICE_DESCRIPTION)
    task = asyncio.create_task(worker._connect())
    try:
        await asyncio.sleep(0)
        appliance.connect.assert_awaited_once()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_thousand_refusals_backoff_and_cancel(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Track retry frequency and ownership without waiting for wall-clock backoff."""
    real_sleep = asyncio.sleep
    delays = []
    suspended = asyncio.Event()
    parked = asyncio.Event()

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)
        if len(delays) == 1_000:
            suspended.set()
            await parked.wait()
        await real_sleep(0)

    appliance = Mock(
        info=DEVICE_DESCRIPTION["info"],
        connect=AsyncMock(side_effect=ConnectionRefusedError),
        close=AsyncMock(),
        disconnect=AsyncMock(),
    )
    monkeypatch.setattr(coordinator, "HomeAppliance", Mock(return_value=appliance))
    monkeypatch.setattr(coordinator, "uniform", lambda _lower, upper: upper)
    monkeypatch.setattr(coordinator, "sleep", fake_sleep)
    entry = CONFIG_ENTRIES[0]
    worker = coordinator.HomeConnectCoordinator(hass, entry, DEVICE_DESCRIPTION)
    worker.start()
    original_task = worker._worker
    worker.start()
    try:
        async with asyncio.timeout(2):
            await suspended.wait()
        assert worker._worker is original_task
        assert appliance.connect.await_count == appliance.disconnect.await_count == 1_000
        assert delays[:8] == [5, 10, 20, 40, 80, 160, 300, 300]
        assert set(delays[8:]) == {300}
        assert not worker.connected
    finally:
        await worker.close()
    assert original_task.cancelled()
    assert worker.next_retry is None
    assert worker.lifecycle.initialization_failures == 1_000
    assert worker.lifecycle.reconnect_attempts == 999
    assert worker.lifecycle.unexpected_disconnects == 0
    assert worker.lifecycle.last_disconnect_reason == "intentional_unload"
    appliance.close.assert_awaited_once()


async def test_transport_disconnect_and_recovery_counters(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Transport loss, recovery and intentional shutdown remain distinct."""
    recovered = asyncio.Event()
    calls = 0

    async def wait_disconnected() -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            return
        recovered.set()
        await asyncio.Event().wait()

    appliance = Mock(
        connected=True,
        connect=AsyncMock(),
        wait_disconnected=AsyncMock(side_effect=wait_disconnected),
        disconnect=AsyncMock(),
        close=AsyncMock(),
    )
    monkeypatch.setattr(coordinator, "HomeAppliance", Mock(return_value=appliance))
    monkeypatch.setattr(coordinator, "sleep", AsyncMock())
    worker = coordinator.HomeConnectCoordinator(hass, CONFIG_ENTRIES[0], DEVICE_DESCRIPTION)
    worker.start()
    try:
        async with asyncio.timeout(2):
            await recovered.wait()
        assert worker.lifecycle.successful_connections == 2
        assert worker.lifecycle.unexpected_disconnects == 1
        assert worker.lifecycle.reconnect_attempts == 1
        assert worker.lifecycle.last_event == "reconnected"
        assert worker.lifecycle.last_disconnect_reason == "connection_lost"
    finally:
        await worker.close("shutdown")
    assert worker.lifecycle.unexpected_disconnects == 1
    assert worker.lifecycle.last_disconnect_reason == "shutdown"


async def test_close_cancels_active_connect(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unload cancels the active connection attempt before closing the appliance."""
    connecting = asyncio.Event()
    cancelled = asyncio.Event()

    async def connect() -> None:
        connecting.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    appliance = Mock(
        info=DEVICE_DESCRIPTION["info"],
        connect=AsyncMock(side_effect=connect),
        close=AsyncMock(),
        disconnect=AsyncMock(),
    )
    monkeypatch.setattr(coordinator, "HomeAppliance", Mock(return_value=appliance))
    worker = coordinator.HomeConnectCoordinator(hass, CONFIG_ENTRIES[0], DEVICE_DESCRIPTION)
    worker.start()
    async with asyncio.timeout(2):
        await connecting.wait()
        await worker.close()
    assert cancelled.is_set()
    appliance.disconnect.assert_awaited_once()
    appliance.close.assert_awaited_once()


async def test_offline_appliance_does_not_delay_other_appliance(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An offline entry backs off while a second entry becomes available."""
    retrying = asyncio.Event()
    available = asyncio.Event()
    hold = asyncio.Event()

    async def backoff(_delay: float) -> None:
        retrying.set()
        await hold.wait()

    async def wait_disconnected() -> None:
        available.set()
        await hold.wait()

    offline = Mock(
        info=DEVICE_DESCRIPTION["info"],
        connect=AsyncMock(side_effect=ConnectionRefusedError),
        disconnect=AsyncMock(),
        close=AsyncMock(),
    )
    online = Mock(
        info=DEVICE_DESCRIPTION["info"],
        connected=True,
        connect=AsyncMock(),
        wait_disconnected=AsyncMock(side_effect=wait_disconnected),
        disconnect=AsyncMock(),
        close=AsyncMock(),
    )
    monkeypatch.setattr(coordinator, "sleep", backoff)
    monkeypatch.setattr(coordinator, "HomeAppliance", Mock(side_effect=[offline, online]))
    workers = [
        coordinator.HomeConnectCoordinator(hass, entry, DEVICE_DESCRIPTION)
        for entry in CONFIG_ENTRIES
    ]
    for worker in workers:
        worker.start()
    try:
        async with asyncio.timeout(2):
            await retrying.wait()
            await available.wait()
        assert not workers[0].connected
        assert workers[1].connected
        await workers[0].close()
        assert workers[1].connected
    finally:
        await asyncio.gather(*(worker.close() for worker in workers))
