"""Match imported profiles to Home Assistant's existing mDNS cache."""

from __future__ import annotations

from ipaddress import ip_address
from types import SimpleNamespace
from typing import TYPE_CHECKING

from custom_components.homeconnect_local_auto import config_flow, discovery
from zeroconf import DNSAddress, DNSCache, DNSPointer, DNSService, DNSText
from zeroconf.const import _CLASS_IN, _TYPE_A, _TYPE_PTR, _TYPE_SRV, _TYPE_TXT

if TYPE_CHECKING:
    import pytest
    from homeassistant.core import HomeAssistant


def test_cache_matching_uses_exact_appliance_id(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use a fresh cached address, and fall back for ambiguous or absent matches."""
    service = discovery.HOME_CONNECT_SERVICE
    cache = DNSCache()

    def add_appliance(name: str, appliance_id: str, host: str, *, ttl: int = 120) -> None:
        instance = f"{name}.{service}"
        server = f"{name}.local."
        txt = f"id={appliance_id}".encode()
        cache.async_add_records(
            [
                DNSPointer(service, _TYPE_PTR, _CLASS_IN, ttl, instance),
                DNSService(instance, _TYPE_SRV, _CLASS_IN, ttl, 0, 0, 443, server),
                DNSText(instance, _TYPE_TXT, _CLASS_IN, ttl, bytes([len(txt)]) + txt),
                DNSAddress(server, _TYPE_A, _CLASS_IN, ttl, ip_address(host).packed),
            ]
        )

    hass.config.components.add("zeroconf")
    monkeypatch.setattr(
        discovery.zeroconf,
        "async_get_async_zeroconf",
        lambda _hass: SimpleNamespace(zeroconf=SimpleNamespace(cache=cache)),
    )
    add_appliance("one", "appliance-1", "192.0.2.1")
    add_appliance("two", "appliance-12", "192.0.2.2")
    add_appliance("expired", "appliance-1", "192.0.2.3", ttl=0)
    assert config_flow._cached_appliance_host(hass, "appliance-1") == "192.0.2.1"
    assert config_flow._cached_appliance_host(hass, "missing") is None

    add_appliance("ambiguous", "appliance-1", "192.0.2.4")
    assert config_flow._cached_appliance_host(hass, "appliance-1") is None
