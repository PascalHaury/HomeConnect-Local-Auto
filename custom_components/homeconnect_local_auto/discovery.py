"""Read Home Assistant's existing mDNS cache without sending queries."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components import zeroconf
from zeroconf import BadTypeInNameException, DNSPointer, IPVersion, current_time_millis
from zeroconf.asyncio import AsyncServiceInfo

if TYPE_CHECKING:
    from collections.abc import Iterator
    from ipaddress import IPv4Address, IPv6Address

    from homeassistant.core import HomeAssistant

HOME_CONNECT_SERVICE = "_homeconnect._tcp.local."


def cached_appliance_addresses(
    hass: HomeAssistant, appliance_id: str
) -> Iterator[list[IPv4Address | IPv6Address]]:
    """Yield usable addresses for each fresh service matching the exact appliance ID."""
    if zeroconf.DOMAIN not in hass.config.components:
        return

    instance = zeroconf.async_get_async_zeroconf(hass).zeroconf
    now = current_time_millis()
    appliance_key = appliance_id.encode()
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
        yield [
            address
            for address in service.ip_addresses_by_version(IPVersion.All)
            if not (address.is_link_local or address.is_unspecified or address.is_multicast)
        ]
