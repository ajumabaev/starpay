"""Outbound proxy profiles for Fragment (rotating) vs Telethon (sticky).

DataImpulse (and similar residential providers) must NOT share one endpoint:

* Fragment / Cloudflare — rotating residential HTTP (new IP per request).
* Telethon MTProto — sticky SOCKS per account (stable IP for the session).

Never route TonAPI, Bot API, or Fragment NFT CDN through these proxies —
that burns paid traffic for hosts that accept datacenter IPs.
"""

from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from typing import Any, Iterator
from urllib.parse import quote

from django.conf import settings

logger = logging.getLogger(__name__)

_FRAGMENT_PATCH_DEPTH = 0
_FRAGMENT_PATCH_LOCK = threading.Lock()
_ORIG_ASYNC_CLIENT = None
_ORIG_SYNC_CLIENT = None
_HTTP_UTILS_PATCHED = False


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def dataimpulse_login() -> str:
    return (getattr(settings, "DATAIMPULSE_LOGIN", None) or "").strip()


def dataimpulse_password() -> str:
    return (getattr(settings, "DATAIMPULSE_PASSWORD", None) or "").strip()


def dataimpulse_host() -> str:
    return (getattr(settings, "DATAIMPULSE_HOST", None) or "gw.dataimpulse.com").strip()


def dataimpulse_country() -> str:
    """Optional ISO country for DI ``__cr.xx`` (empty = auto)."""
    return (getattr(settings, "DATAIMPULSE_COUNTRY", None) or "").strip().lower()


def _di_login_with_params(*extra: str) -> str:
    login = dataimpulse_login()
    if not login:
        return ""
    parts = [p for p in extra if p]
    country = dataimpulse_country()
    if country and not any(p.startswith("cr.") for p in parts):
        parts.insert(0, f"cr.{country}")
    if not parts:
        return login
    return f"{login}__{';'.join(parts)}"


def fragment_proxy_enabled() -> bool:
    explicit = (getattr(settings, "FRAGMENT_PROXY_ENABLED", None) or "").strip()
    if explicit:
        return _truthy(explicit)
    return bool(fragment_proxy_url())


def fragment_proxy_url() -> str | None:
    """Rotating HTTP(S) proxy URL for Fragment.com only (port 823 by default)."""
    override = (getattr(settings, "FRAGMENT_HTTP_PROXY", None) or "").strip()
    if override:
        return override
    login = dataimpulse_login()
    password = dataimpulse_password()
    if not login or not password:
        return None
    host = dataimpulse_host()
    port = int(getattr(settings, "FRAGMENT_PROXY_PORT", 823) or 823)
    user = _di_login_with_params()
    return f"http://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}"


def telethon_proxy_enabled() -> bool:
    explicit = (getattr(settings, "TELETHON_PROXY_ENABLED", None) or "").strip()
    if explicit:
        return _truthy(explicit)
    return bool(dataimpulse_login() and dataimpulse_password())


def telethon_proxy_roles() -> set[str]:
    """Which Account roles may use sticky residential MTProto.

    Default ``nft_parse`` only — catalog RPCs are tiny. Gift sticker downloads and
    HUMO monitor stay on the server IP so we do not burn GB of photo traffic.
    Set ``TELETHON_PROXY_ROLES=all`` (or comma list) to widen.
    """
    raw = (getattr(settings, "TELETHON_PROXY_ROLES", None) or "nft_parse").strip().lower()
    if not raw:
        return {"nft_parse"}
    parts = {p.strip() for p in raw.replace(";", ",").split(",") if p.strip()}
    return parts or {"nft_parse"}


def telethon_account_should_proxy(account: Any | None = None, *, account_id: int | None = None) -> bool:
    if not telethon_proxy_enabled():
        return False
    roles = telethon_proxy_roles()
    if "all" in roles or "*" in roles:
        return True

    acc = account
    if acc is None and account_id is not None:
        try:
            from .models import Account

            acc = Account.objects.filter(pk=int(account_id)).only(
                "id", "nft_parse", "gift_ops", "monitor_enabled"
            ).first()
        except Exception:  # noqa: BLE001
            acc = None
    if acc is None:
        # Unknown account — do not guess; stay direct (safer for media paths).
        return False

    if getattr(acc, "nft_parse", False) and "nft_parse" in roles:
        return True
    if getattr(acc, "gift_ops", False) and "gift_ops" in roles:
        return True
    if getattr(acc, "monitor_enabled", False) and "monitor" in roles:
        return True
    return False


def telethon_sticky_port(account_id: int | None) -> int:
    """Stable sticky port in DataImpulse range 10000–20000 per account."""
    base = int(getattr(settings, "TELETHON_PROXY_PORT_BASE", 10000) or 10000)
    base = max(10000, min(20000, base))
    if account_id is None:
        return base
    # Spread accounts across sticky ports without colliding with rotating 823/824.
    span = 20000 - base + 1
    return base + (int(account_id) % span)


def telethon_proxy_dict(
    account_id: int | None = None,
    *,
    account: Any | None = None,
) -> dict[str, Any] | None:
    """Telethon ``proxy=`` dict (SOCKS5 sticky). One IP per account while sticky TTL holds.

    Returns None when this account role is not allowed to use residential proxy
    (default: only ``nft_parse`` — never gift media downloads).
    """
    if not telethon_account_should_proxy(account, account_id=account_id):
        return None
    login = dataimpulse_login()
    password = dataimpulse_password()
    if not login or not password:
        return None

    host = dataimpulse_host()
    port = telethon_sticky_port(account_id if account_id is not None else getattr(account, "pk", None))
    ttl = int(getattr(settings, "TELETHON_PROXY_SESSTTL", 60) or 60)
    ttl = max(1, min(120, ttl))
    # Port binds sticky IP; sessttl controls how long DI holds it.
    user = _di_login_with_params(f"sessttl.{ttl}")
    proto = (getattr(settings, "TELETHON_PROXY_PROTOCOL", "socks5") or "socks5").strip().lower()
    if proto not in {"socks5", "socks4", "http"}:
        proto = "socks5"
    return {
        "proxy_type": proto,
        "addr": host,
        "port": port,
        "username": user,
        "password": password,
        "rdns": True,
    }


def direct_httpx_client(**kwargs: Any):
    """httpx client that never uses env ``HTTP_PROXY`` or DataImpulse.

    Use for nft.fragment.com CDN, TonAPI, Bot API — large/binary payloads.
    Passes empty ``mounts`` so even inside ``fragment_http_proxy_patch`` CDN
    stays direct (patch only injects mounts when the kwarg is omitted).
    """
    import httpx

    kwargs.setdefault("trust_env", False)
    kwargs.setdefault("mounts", {})
    kwargs.pop("proxy", None)
    kwargs.pop("proxies", None)
    return httpx.Client(**kwargs)


def _fragment_mounts(proxy_url: str) -> dict[str, Any]:
    import httpx

    transport = httpx.AsyncHTTPTransport(proxy=proxy_url)
    # ONLY apex fragment.com — never nft.fragment.com (CDN images/lottie).
    return {
        "https://fragment.com": transport,
        "http://fragment.com": transport,
        "https://www.fragment.com": transport,
        "http://www.fragment.com": transport,
    }


def _sync_fragment_mounts(proxy_url: str) -> dict[str, Any]:
    import httpx

    transport = httpx.HTTPTransport(proxy=proxy_url)
    return {
        "https://fragment.com": transport,
        "http://fragment.com": transport,
        "https://www.fragment.com": transport,
        "http://www.fragment.com": transport,
    }


def fragment_proxy_hosts() -> frozenset[str]:
    """Hosts allowed through the Fragment rotating proxy (no CDN subdomains)."""
    return frozenset({"fragment.com", "www.fragment.com"})


@contextmanager
def fragment_http_proxy_patch() -> Iterator[None]:
    """Route FragmentAPI/httpx calls to fragment.com via rotating residential proxy.

    Uses host mounts so tonapi.io and other hosts stay on the server IP.
    """
    global _FRAGMENT_PATCH_DEPTH, _ORIG_ASYNC_CLIENT, _ORIG_SYNC_CLIENT

    proxy_url = fragment_proxy_url() if fragment_proxy_enabled() else None
    if not proxy_url:
        yield
        return

    import httpx

    with _FRAGMENT_PATCH_LOCK:
        if _FRAGMENT_PATCH_DEPTH == 0:
            _ORIG_ASYNC_CLIENT = httpx.AsyncClient
            _ORIG_SYNC_CLIENT = httpx.Client
            orig_async = _ORIG_ASYNC_CLIENT
            orig_sync = _ORIG_SYNC_CLIENT

            class _ProxiedAsyncClient(orig_async):  # type: ignore[valid-type,misc]
                def __init__(self, *args: Any, **kwargs: Any) -> None:
                    # Ignore process-wide HTTP_PROXY — only our fragment.com mounts.
                    kwargs.setdefault("trust_env", False)
                    if "proxy" not in kwargs and "mounts" not in kwargs:
                        kwargs["mounts"] = _fragment_mounts(proxy_url)
                    # Refuse accidental global proxy that would pull CDN through DI.
                    if kwargs.get("proxy"):
                        logger.warning("fragment_proxy_ignored_global_proxy_kwarg")
                        kwargs.pop("proxy", None)
                        kwargs.setdefault("mounts", _fragment_mounts(proxy_url))
                    super().__init__(*args, **kwargs)

            class _ProxiedSyncClient(orig_sync):  # type: ignore[valid-type,misc]
                def __init__(self, *args: Any, **kwargs: Any) -> None:
                    kwargs.setdefault("trust_env", False)
                    if "proxy" not in kwargs and "mounts" not in kwargs:
                        kwargs["mounts"] = _sync_fragment_mounts(proxy_url)
                    if kwargs.get("proxy"):
                        kwargs.pop("proxy", None)
                        kwargs.setdefault("mounts", _sync_fragment_mounts(proxy_url))
                    super().__init__(*args, **kwargs)

            httpx.AsyncClient = _ProxiedAsyncClient  # type: ignore[misc,assignment]
            httpx.Client = _ProxiedSyncClient  # type: ignore[misc,assignment]
            _install_fragment_http_utils_curl(proxy_url)
            logger.info("fragment_http_proxy_enabled host=fragment.com via rotating proxy")
        _FRAGMENT_PATCH_DEPTH += 1

    try:
        yield
    finally:
        with _FRAGMENT_PATCH_LOCK:
            _FRAGMENT_PATCH_DEPTH = max(0, _FRAGMENT_PATCH_DEPTH - 1)
            if _FRAGMENT_PATCH_DEPTH == 0 and _ORIG_ASYNC_CLIENT is not None:
                httpx.AsyncClient = _ORIG_ASYNC_CLIENT  # type: ignore[misc,assignment]
                httpx.Client = _ORIG_SYNC_CLIENT  # type: ignore[misc,assignment]
                _ORIG_ASYNC_CLIENT = None
                _ORIG_SYNC_CLIENT = None


def _install_fragment_http_utils_curl(proxy_url: str) -> None:
    """Prefer curl_cffi for Fragment page GETs (TLS impersonation + rotating IP)."""
    global _HTTP_UTILS_PATCHED
    if _HTTP_UTILS_PATCHED:
        return
    try:
        from curl_cffi.requests import AsyncSession
    except ImportError:
        logger.warning("curl_cffi not installed — Fragment GETs use httpx+proxy only")
        return

    try:
        from FragmentAPI.exceptions import FragmentPageError, ParseError
        from FragmentAPI.utils import http as frag_http
    except ImportError:
        return

    impersonate = (getattr(settings, "FRAGMENT_CURL_IMPERSONATE", None) or "chrome120").strip() or "chrome120"

    def _parse_json(response: Any, context: str) -> dict[str, Any]:
        try:
            data = response.json()
        except Exception as exc:  # noqa: BLE001
            raise ParseError(ParseError.UNPARSEABLE.format(context=context, exc=exc)) from exc
        if not isinstance(data, dict):
            raise ParseError(ParseError.UNPARSEABLE.format(context=context, exc="not a JSON object"))
        return data

    async def fetch_page_ajax(cookies, headers, page_url, timeout=20.0):  # noqa: ANN001
        ajax_headers = frag_http._make_ajax_headers(headers)
        async with AsyncSession(
            cookies=cookies,
            timeout=timeout,
            proxy=proxy_url,
            impersonate=impersonate,
            allow_redirects=False,
        ) as session:
            response = await session.get(page_url, headers=ajax_headers)
        if response.status_code == 302:
            raise FragmentPageError(FragmentPageError.ITEM_NOT_FOUND.format(url=page_url))
        if response.status_code != 200:
            raise FragmentPageError(
                FragmentPageError.BAD_STATUS.format(status=response.status_code, url=page_url)
            )
        return _parse_json(response, f"page {page_url}")

    async def fetch_fragment_hash(cookies, headers, page_url, timeout=20.0):  # noqa: ANN001
        full_headers = frag_http._make_full_page_headers()
        async with AsyncSession(
            cookies=cookies,
            timeout=timeout,
            proxy=proxy_url,
            impersonate=impersonate,
        ) as session:
            response = await session.get("https://fragment.com", headers=full_headers)
        if response.status_code != 200:
            raise FragmentPageError(
                FragmentPageError.BAD_STATUS.format(
                    status=response.status_code,
                    url="https://fragment.com",
                )
            )
        return frag_http._extract_hash_from_text(response.text, "https://fragment.com")

    frag_http.fetch_page_ajax = fetch_page_ajax  # type: ignore[assignment]
    frag_http.fetch_fragment_hash = fetch_fragment_hash  # type: ignore[assignment]
    _HTTP_UTILS_PATCHED = True
    logger.info("fragment_curl_cffi_hash_fetch enabled impersonate=%s", impersonate)
