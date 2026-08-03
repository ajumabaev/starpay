"""Resolve the real client IP — Cloudflare proxy, reverse proxy, or direct."""

from __future__ import annotations

import ipaddress


def _parse_ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    value = (value or "").strip()
    if not value or value.startswith("{"):
        return None
    if value.count(":") == 1 and "." in value:
        value = value.split(":", 1)[0]
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def _first_valid_ip(header_value: str) -> str | None:
    for part in header_value.split(","):
        candidate = part.strip()
        if _parse_ip(candidate):
            return candidate
    return None


def _from_trusted_proxy(remote_addr: str) -> bool:
    """Backend is only reachable via Caddy on the Docker/private network."""
    ip = _parse_ip(remote_addr)
    if ip is None:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


def client_ip(request) -> str:
    meta = request.META
    remote = (meta.get("REMOTE_ADDR") or "").strip()

    if not _from_trusted_proxy(remote):
        return remote or "unknown"

    cf = (meta.get("HTTP_CF_CONNECTING_IP") or "").strip()
    if _parse_ip(cf):
        return cf

    real = _first_valid_ip(meta.get("HTTP_X_REAL_IP") or "")
    if real:
        return real

    forwarded = _first_valid_ip(meta.get("HTTP_X_FORWARDED_FOR") or "")
    if forwarded:
        return forwarded

    return remote or "unknown"
