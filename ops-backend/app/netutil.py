"""Client address helpers (never used to store full IP addresses)."""

from __future__ import annotations

import ipaddress

from flask import request


def client_ip() -> str:
    """Remote address as seen by the app (ProxyFix is applied when trusted)."""
    return request.remote_addr or "unknown"


def ip_prefix(ip: str | None) -> str | None:
    """Truncate an address to a coarse network prefix for the sync log."""
    if not ip:
        return None
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if isinstance(address, ipaddress.IPv4Address):
        return ".".join(str(address).split(".")[:3]) + ".0/24"
    return ":".join(str(address).split(":")[:3]) + "::/48"
