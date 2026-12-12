"""Regression tests for the per-appliance connection worker."""

from __future__ import annotations

import asyncio
from ipaddress import ip_address
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, Mock

import pytest
from custom_components.homeconnect_local_auto import coordinator
from custom_components.homeconnect_local_auto.const import CONF_MANUAL_HOST
from homeassistant.const import CONF_HOST
from homeconnect_websocket import ConnectionFailedError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .const import CONFIG_ENTRIES, DEVICE_DESCRIPTION, DOMAIN

if TYPE_CHECKING:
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


@pytest.mark.parametrize("cleanup_fails", [False, True])
async def test_transport_disconnect_and_recovery_counters(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, *, cleanup_fails: bool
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
        disconnect=AsyncMock(side_effect=[OSError(), None] if cleanup_fails else None),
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
        assert worker.lifecycle.last_connection_failure == "connection_lost"
        assert worker.lifecycle.last_recovered_at is not None
        assert worker.last_failure is None
        assert worker.lifecycle.cleanup_failures == int(cleanup_fails)
        assert worker.lifecycle.unexpected_worker_exits == 0
    finally:
        await worker.close("shutdown")
    assert worker.lifecycle.unexpected_disconnects == 1
    assert worker.lifecycle.last_disconnect_reason == "shutdown"
    assert worker.lifecycle.last_connection_failure == "connection_lost"


async def test_unexpected_worker_exit_is_observable(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A programming error is visible without logging its message or spawning a worker."""
    appliance = Mock(
        connect=AsyncMock(side_effect=ArithmeticError("synthetic-secret")),
        disconnect=AsyncMock(),
        close=AsyncMock(),
    )
    monkeypatch.setattr(coordinator, "HomeAppliance", Mock(return_value=appliance))
    worker = coordinator.HomeConnectCoordinator(hass, CONFIG_ENTRIES[0], DEVICE_DESCRIPTION)
    worker.start()
    observed = asyncio.Event()
    worker._worker.add_done_callback(lambda _task: observed.set())
    try:
        async with asyncio.timeout(2):
            await observed.wait()
        assert worker.lifecycle.unexpected_worker_exits == 1
        assert worker.lifecycle.last_event == "worker_stopped"
        assert worker.last_failure == "worker_stopped"
        assert "ArithmeticError" in caplog.text
        assert "synthetic-secret" not in caplog.text
        appliance.disconnect.assert_awaited_once()
    finally:
        await worker.close()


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


@pytest.mark.parametrize("old_host_recovers", [True, False])
async def test_recovery_keeps_host_until_an_alternate_initializes(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, *, old_host_recovers: bool
) -> None:
    """Retry the working host first and persist only a successfully initialized alternate."""
    data = CONFIG_ENTRIES[0].data
    entry = MockConfigEntry(domain=DOMAIN, data=data)
    entry.add_to_hass(hass)
    old_host = data[CONF_HOST]
    unreachable_host = "192.0.2.2"
    new_host = "2001:db8::2"
    host = old_host
    attempts = []
    recovered = asyncio.Event()

    def switch_host(replacement: str) -> None:
        nonlocal host
        host = replacement

    async def connect() -> None:
        assert entry.data[CONF_HOST] == old_host
        attempts.append(host)
        if not old_host_recovers and len(attempts) in (2, 3, 4):
            raise ConnectionRefusedError

    async def wait_disconnected() -> None:
        if len(attempts) == 1:
            worker.consider_discovery((ip_address(new_host), ip_address(unreachable_host)))
            return
        recovered.set()
        await asyncio.Event().wait()

    appliance = Mock(
        connected=True,
        connect=AsyncMock(side_effect=connect),
        set_disconnected_host=Mock(side_effect=switch_host),
        wait_disconnected=AsyncMock(side_effect=wait_disconnected),
        disconnect=AsyncMock(),
        close=AsyncMock(),
    )
    backoff = AsyncMock()
    monkeypatch.setattr(coordinator, "sleep", backoff)
    monkeypatch.setattr(coordinator, "uniform", lambda _lower, upper: upper)
    monkeypatch.setattr(coordinator, "HomeAppliance", Mock(return_value=appliance))
    reload = AsyncMock()
    monkeypatch.setattr(hass.config_entries, "async_reload", reload)
    worker = coordinator.HomeConnectCoordinator(hass, entry, DEVICE_DESCRIPTION)
    worker.start()
    try:
        async with asyncio.timeout(2):
            await recovered.wait()
        assert worker.connected
        assert worker.lifecycle.unexpected_disconnects == 1
        if old_host_recovers:
            assert attempts == [old_host, old_host]
            assert entry.data[CONF_HOST] == old_host
            assert worker.lifecycle.discovery_address_changes == 0
        else:
            assert attempts == [old_host, old_host, unreachable_host, old_host, new_host]
            assert entry.data[CONF_HOST] == new_host
            assert worker.lifecycle.discovery_address_changes == 1
        assert [call.args[0] for call in backoff.await_args_list] == [
            5 * 2**index for index in range(len(attempts) - 1)
        ]
        reload.assert_not_awaited()
    finally:
        await worker.close()


async def test_promoted_candidate_is_removed_and_other_candidates_expire(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep other recent addresses within the cap and age out old announcements."""
    monkeypatch.setattr(coordinator, "HomeAppliance", Mock())
    entry = MockConfigEntry(domain=DOMAIN, data=CONFIG_ENTRIES[0].data)
    entry.add_to_hass(hass)
    worker = coordinator.HomeConnectCoordinator(hass, entry, DEVICE_DESCRIPTION)
    advertised = [ip_address(f"192.0.2.{index}") for index in range(10, 22)]
    worker.consider_discovery(advertised)
    assert worker._recovery_hosts() == tuple(map(str, advertised[:8]))

    worker._record_initialized_connection(str(advertised[0]))
    assert worker._recovery_hosts() == tuple(map(str, advertised[1:8]))
    assert entry.data[CONF_HOST] == str(advertised[0])

    worker._discovery_expires = hass.loop.time()
    assert worker._recovery_hosts() == ()


@pytest.mark.parametrize("manual_host", [False, True])
async def test_startup_recovery_uses_passive_cache_after_failure(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, *, manual_host: bool
) -> None:
    """An announcement processed before setup can still be found during recovery."""
    data = {**CONFIG_ENTRIES[0].data, CONF_MANUAL_HOST: manual_host}
    entry = MockConfigEntry(domain=DOMAIN, unique_id="synthetic", data=data)
    entry.add_to_hass(hass)
    alternate = ip_address("192.0.2.42")
    cache = Mock(return_value=[[alternate]])
    ready = asyncio.Event()

    async def connected() -> None:
        ready.set()
        await asyncio.Event().wait()

    async def connect() -> None:
        assert entry.data[CONF_HOST] == data[CONF_HOST]
        if appliance.connect.await_count == 1:
            cache.assert_not_called()
            raise ConnectionRefusedError

    appliance = Mock(
        connected=True,
        connect=AsyncMock(side_effect=connect),
        wait_disconnected=AsyncMock(side_effect=connected),
        disconnect=AsyncMock(),
        close=AsyncMock(),
    )
    monkeypatch.setattr(coordinator, "cached_appliance_addresses", cache)
    monkeypatch.setattr(coordinator, "sleep", AsyncMock())
    monkeypatch.setattr(coordinator, "HomeAppliance", Mock(return_value=appliance))
    worker = coordinator.HomeConnectCoordinator(hass, entry, DEVICE_DESCRIPTION)
    worker.start()
    try:
        async with asyncio.timeout(2):
            await ready.wait()
        if manual_host:
            cache.assert_not_called()
            appliance.set_disconnected_host.assert_not_called()
            assert entry.data[CONF_HOST] == data[CONF_HOST]
        else:
            cache.assert_called_once_with(hass, entry.unique_id)
            appliance.set_disconnected_host.assert_called_once_with(str(alternate))
            assert entry.data[CONF_HOST] == str(alternate)
    finally:
        await worker.close()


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
