"""Outbound proxy profiles for Fragment (rotating) vs Telethon (sticky).

DataImpulse (and similar residential providers) must NOT share one endpoint:

* Fragment / Cloudflare — residential HTTP port 823.
  Within one ``fragment_http_proxy_patch()`` call we pin a sticky DI session so
  hash GET + API POSTs share an IP; between calls the session id rotates.
  Page GETs and API POSTs use curl_cffi Chrome TLS when the proxy is on.
* Telethon MTProto — sticky SOCKS per account (stable IP for the session).

Never route TonAPI, Bot API, or Fragment NFT CDN through these proxies —
that burns paid traffic for hosts that accept datacenter IPs.
"""

from __future__ import annotations

import logging
import secrets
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
_ORIG_FRAG_HTTP: dict[str, Any] = {}

# Temporary direct-only mode after repeated proxy transport failures.
# Keep short: curl_cffi still runs without DI so CF is less likely to 403.
# Shared via Django cache so all gunicorn/Celery workers arm bypass together
# (process-local alone lets other workers keep hammering DataImpulse).
_PROXY_BYPASS_LOCK = threading.Lock()
_PROXY_BYPASS_UNTIL: dict[str, float] = {"fragment": 0.0, "telethon": 0.0}
PROXY_BYPASS_TTL_SEC = 120
_PROXY_BYPASS_CACHE_PREFIX = "outbound_proxy:bypass:"


def force_proxy_bypass(
    kind: str,
    *,
    ttl_sec: int = PROXY_BYPASS_TTL_SEC,
    reason: str = "",
) -> None:
    """Skip proxy for ``kind`` (``fragment`` / ``telethon``) until TTL elapses."""
    import time

    key = (kind or "").strip().lower()
    if key not in _PROXY_BYPASS_UNTIL:
        return
    ttl = max(30, int(ttl_sec))
    until = time.monotonic() + ttl
    with _PROXY_BYPASS_LOCK:
        _PROXY_BYPASS_UNTIL[key] = max(_PROXY_BYPASS_UNTIL[key], until)
    try:
        from django.core.cache import cache

        cache.set(f"{_PROXY_BYPASS_CACHE_PREFIX}{key}", "1", timeout=ttl)
    except Exception:  # noqa: BLE001
        pass
    detail = (reason or "").strip()[:320]
    logger.warning(
        "proxy_bypass_armed kind=%s ttl_sec=%s reason=%s",
        key,
        ttl,
        detail or "-",
    )
    if key == "fragment":
        try:
            from django.core.cache import cache
            from .ops_alerts import enqueue_ops_alert

            if cache.add("ops:proxy_bypass_alert:fragment", "1", timeout=ttl):
                lines = [
                    "⚠️ Fragment proxy bypass armed",
                    detail
                    or "DataImpulse transport failed twice after a sticky session retry.",
                    f"Direct mode for ~{ttl}s.",
                    "Quotes may use stale prices; watch for Cloudflare blocks on origin IP.",
                ]
                enqueue_ops_alert("\n".join(lines))
        except Exception:  # noqa: BLE001
            pass


def clear_proxy_bypass(kind: str | None = None) -> None:
    """Clear bypass for one kind or all (tests / admin)."""
    with _PROXY_BYPASS_LOCK:
        if kind is None:
            keys = list(_PROXY_BYPASS_UNTIL.keys())
            for key in keys:
                _PROXY_BYPASS_UNTIL[key] = 0.0
        else:
            key = (kind or "").strip().lower()
            keys = [key] if key in _PROXY_BYPASS_UNTIL else []
            if key in _PROXY_BYPASS_UNTIL:
                _PROXY_BYPASS_UNTIL[key] = 0.0
    try:
        from django.core.cache import cache

        for key in keys:
            cache.delete(f"{_PROXY_BYPASS_CACHE_PREFIX}{key}")
    except Exception:  # noqa: BLE001
        pass


def is_proxy_bypassed(kind: str) -> bool:
    import time

    key = (kind or "").strip().lower()
    with _PROXY_BYPASS_LOCK:
        until = float(_PROXY_BYPASS_UNTIL.get(key) or 0.0)
    if until > time.monotonic():
        return True
    try:
        from django.core.cache import cache

        if cache.get(f"{_PROXY_BYPASS_CACHE_PREFIX}{key}"):
            # Sync a short local window so we don't hit cache on every request.
            with _PROXY_BYPASS_LOCK:
                _PROXY_BYPASS_UNTIL[key] = max(
                    float(_PROXY_BYPASS_UNTIL.get(key) or 0.0),
                    time.monotonic() + 30,
                )
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


def is_proxy_transport_failure(exc: BaseException) -> bool:
    """True for dead/banned/unreachable proxy — not Fragment auth or business errors."""
    name = exc.__class__.__name__
    if name in {"CookieError", "VerificationError", "ClientError", "FragmentHttpBlocked"}:
        return False
    message = (str(exc) or "").lower()
    tokens = (
        "curl: (7)",
        "curl: (28)",
        "curl: (35)",
        "curl: (56)",
        "timed out",
        "timeout",
        "connection refused",
        "connection reset",
        "failed to perform",
        "proxy error",
        "proxyconnect",
        "socks",
        "tunnel connection failed",
        "407",
        "proxy authentication",
        "network is unreachable",
        "name or service not known",
        "temporary failure in name resolution",
        "wrong_version_number",
        "ssl",
        "certificate",
        "connecterror",
        "proxyerror",
    )
    return any(token in message for token in tokens)


class FragmentHttpBlocked(Exception):
    """Cloudflare/WAF (or empty body) blocked Fragment HTTP — not cookie expiry."""

    def __init__(self, status: int, context: str, snippet: str = "") -> None:
        self.status = int(status)
        self.context = context
        self.snippet = (snippet or "")[:160]
        extra = f" body={self.snippet!r}" if self.snippet else ""
        super().__init__(f"Fragment HTTP {self.status} for {context} (WAF/blocked){extra}")


def fragment_http_error_for_status(
    status: int, context: str, snippet: str = ""
) -> BaseException:
    """Map a Fragment.com HTTP status to WAF/5xx vs real session death.

    Library ``BAD_STATUS`` always says "cookies may be invalid" — even on HTTP 500.
    Only login redirects / 401 mean the session is actually gone.
    """
    code = int(status or 0)
    if code in {401, 302, 303, 307, 308}:
        try:
            from FragmentAPI.exceptions import CookieError

            return CookieError(
                f"Fragment returned HTTP {code} for {context}. Session is not authenticated."
            )
        except ImportError:
            pass
    return FragmentHttpBlocked(code, context, snippet)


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
    if is_proxy_bypassed("fragment"):
        return False
    explicit = (getattr(settings, "FRAGMENT_PROXY_ENABLED", None) or "").strip()
    if explicit:
        return _truthy(explicit)
    return bool(fragment_proxy_url())


def fragment_proxy_url(*, sticky_session: str | None = None) -> str | None:
    """HTTP(S) proxy URL for Fragment.com only (port 823 by default).

    When ``sticky_session`` is set (and no full-URL override), DI login gets
    ``__session.<id>`` + ``__sessttl.<n>`` so hash + POSTs in one patch share an IP.
    """
    override = (getattr(settings, "FRAGMENT_HTTP_PROXY", None) or "").strip()
    if override:
        return override
    login = dataimpulse_login()
    password = dataimpulse_password()
    if not login or not password:
        return None
    host = dataimpulse_host()
    port = int(getattr(settings, "FRAGMENT_PROXY_PORT", 823) or 823)
    extras: list[str] = []
    if sticky_session:
        session_id = "".join(ch for ch in sticky_session if ch.isalnum())[:24] or "frag"
        ttl = int(getattr(settings, "FRAGMENT_PROXY_SESSTTL", 60) or 60)
        ttl = max(1, min(120, ttl))
        extras.extend([f"session.{session_id}", f"sessttl.{ttl}"])
    user = _di_login_with_params(*extras)
    return f"http://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}"


def telethon_proxy_enabled() -> bool:
    if is_proxy_bypassed("telethon"):
        return False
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


def telethon_account_should_proxy(
    account: Any | None = None,
    *,
    account_id: int | None = None,
    purpose: str | None = None,
) -> bool:
    """Decide sticky proxy for this Telethon call.

    Prefer ``purpose`` (``nft_parse`` / ``gift_ops`` / ``monitor``): dual-role
    accounts must not force gift/monitor traffic through residential proxy just
    because ``nft_parse`` is also checked. Fall back to account flags only when
    callers omit purpose (e.g. auth login).
    """
    if not telethon_proxy_enabled():
        return False
    roles = telethon_proxy_roles()
    if "all" in roles or "*" in roles:
        return True

    purpose_key = (purpose or "").strip().lower()
    if purpose_key in {"nft_parse", "gift_ops", "monitor"}:
        return purpose_key in roles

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
    purpose: str | None = None,
) -> dict[str, Any] | None:
    """Telethon ``proxy=`` dict (SOCKS5 sticky). One IP per account while sticky TTL holds.

    Returns None when this call purpose / account role is not allowed to use
    residential proxy (default roles: only ``nft_parse``).
    """
    if not telethon_account_should_proxy(account, account_id=account_id, purpose=purpose):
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


def _cookies_from_httpx_session(session: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        jar = getattr(session, "cookies", None)
        if jar is None:
            return out
        if hasattr(jar, "items"):
            for key, value in jar.items():
                out[str(key)] = str(value)
            return out
        for cookie in jar:
            name = getattr(cookie, "name", None)
            value = getattr(cookie, "value", None)
            if name is not None and value is not None:
                out[str(name)] = str(value)
    except Exception:  # noqa: BLE001
        return out
    return out


@contextmanager
def fragment_http_proxy_patch() -> Iterator[None]:
    """FragmentAPI via curl_cffi Chrome TLS; residential DI mounts when proxy is on.

    When DI is bypassed/disabled we still install curl_cffi **without** a proxy so
    Cloudflare does not 403 stock httpx TLS fingerprints on the server IP.
    """
    global _FRAGMENT_PATCH_DEPTH, _ORIG_ASYNC_CLIENT, _ORIG_SYNC_CLIENT

    use_proxy = fragment_proxy_enabled()
    sticky = secrets.token_hex(6) if use_proxy else ""
    proxy_url = fragment_proxy_url(sticky_session=sticky) if use_proxy else None
    if use_proxy and not proxy_url:
        # Credentials missing mid-flight — still prefer Chrome TLS direct.
        use_proxy = False

    import httpx

    with _FRAGMENT_PATCH_LOCK:
        if _FRAGMENT_PATCH_DEPTH == 0:
            _ORIG_ASYNC_CLIENT = httpx.AsyncClient
            _ORIG_SYNC_CLIENT = httpx.Client
            orig_async = _ORIG_ASYNC_CLIENT
            orig_sync = _ORIG_SYNC_CLIENT
            mounts_url = proxy_url if use_proxy else None

            class _ProxiedAsyncClient(orig_async):  # type: ignore[valid-type,misc]
                def __init__(self, *args: Any, **kwargs: Any) -> None:
                    # Ignore process-wide HTTP_PROXY — Fragment must not inherit env proxies.
                    kwargs.setdefault("trust_env", False)
                    if mounts_url and "proxy" not in kwargs and "mounts" not in kwargs:
                        kwargs["mounts"] = _fragment_mounts(mounts_url)
                    if kwargs.get("proxy"):
                        logger.warning("fragment_proxy_ignored_global_proxy_kwarg")
                        kwargs.pop("proxy", None)
                        if mounts_url:
                            kwargs.setdefault("mounts", _fragment_mounts(mounts_url))
                    super().__init__(*args, **kwargs)

            class _ProxiedSyncClient(orig_sync):  # type: ignore[valid-type,misc]
                def __init__(self, *args: Any, **kwargs: Any) -> None:
                    kwargs.setdefault("trust_env", False)
                    if mounts_url and "proxy" not in kwargs and "mounts" not in kwargs:
                        kwargs["mounts"] = _sync_fragment_mounts(mounts_url)
                    if kwargs.get("proxy"):
                        kwargs.pop("proxy", None)
                        if mounts_url:
                            kwargs.setdefault("mounts", _sync_fragment_mounts(mounts_url))
                    super().__init__(*args, **kwargs)

            httpx.AsyncClient = _ProxiedAsyncClient  # type: ignore[misc,assignment]
            httpx.Client = _ProxiedSyncClient  # type: ignore[misc,assignment]
            _install_fragment_http_utils_curl(proxy_url if use_proxy else None)
            if use_proxy and proxy_url:
                logger.info(
                    "fragment_http_proxy_enabled host=fragment.com via sticky session=%s",
                    sticky,
                )
            else:
                logger.info("fragment_http_direct_fingerprint host=fragment.com")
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
                _restore_fragment_http_utils_curl()


def _install_fragment_http_utils_curl(proxy_url: str | None) -> None:
    """curl_cffi for Fragment page GETs + API POSTs (Chrome TLS; optional sticky proxy)."""
    global _HTTP_UTILS_PATCHED
    try:
        from curl_cffi.requests import AsyncSession
    except ImportError:
        logger.warning("curl_cffi not installed — Fragment HTTP uses httpx only")
        return

    try:
        from FragmentAPI.exceptions import FragmentPageError, ParseError
        from FragmentAPI.types.constants import FRAGMENT_BASE_URL
        from FragmentAPI.utils import http as frag_http
    except ImportError:
        return

    impersonate = (getattr(settings, "FRAGMENT_CURL_IMPERSONATE", None) or "chrome120").strip() or "chrome120"

    if not _HTTP_UTILS_PATCHED:
        _ORIG_FRAG_HTTP["fetch_page_ajax"] = frag_http.fetch_page_ajax
        _ORIG_FRAG_HTTP["fetch_fragment_hash"] = frag_http.fetch_fragment_hash
        _ORIG_FRAG_HTTP["post_FragmentAPI"] = frag_http.post_FragmentAPI

    def _session_kwargs(timeout: float) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "timeout": timeout,
            "impersonate": impersonate,
        }
        if proxy_url:
            kwargs["proxy"] = proxy_url
        return kwargs

    def _parse_json(response: Any, context: str) -> dict[str, Any]:
        status = int(getattr(response, "status_code", 0) or 0)
        raw = getattr(response, "content", None) or getattr(response, "text", None) or b""
        if isinstance(raw, str):
            body_len = len(raw)
            snippet = raw[:120]
        else:
            body_len = len(raw)
            try:
                snippet = bytes(raw[:120]).decode("utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                snippet = ""
        if status >= 400:
            raise FragmentHttpBlocked(status, context, snippet)
        if body_len == 0:
            raise FragmentHttpBlocked(status or 0, context, "empty body")
        try:
            data = response.json()
        except Exception as exc:  # noqa: BLE001
            if status and status != 200:
                raise FragmentHttpBlocked(status, context, snippet) from exc
            raise ParseError(ParseError.UNPARSEABLE.format(context=context, exc=exc)) from exc
        if not isinstance(data, dict):
            raise ParseError(ParseError.UNPARSEABLE.format(context=context, exc="not a JSON object"))
        return data

    async def fetch_page_ajax(cookies, headers, page_url, timeout=20.0):  # noqa: ANN001
        ajax_headers = frag_http._make_ajax_headers(headers)
        async with AsyncSession(
            cookies=cookies,
            allow_redirects=False,
            **_session_kwargs(timeout),
        ) as session:
            response = await session.get(page_url, headers=ajax_headers)
        if response.status_code == 302:
            raise FragmentPageError(FragmentPageError.ITEM_NOT_FOUND.format(url=page_url))
        if response.status_code != 200:
            raise FragmentHttpBlocked(
                int(response.status_code),
                f"page {page_url}",
                (getattr(response, "text", None) or "")[:120],
            )
        return _parse_json(response, f"page {page_url}")

    async def fetch_fragment_hash(cookies, headers, page_url, timeout=20.0):  # noqa: ANN001
        full_headers = frag_http._make_full_page_headers()
        async with AsyncSession(
            cookies=cookies,
            **_session_kwargs(timeout),
        ) as session:
            response = await session.get("https://fragment.com", headers=full_headers)
        if response.status_code != 200:
            snippet = (getattr(response, "text", None) or "")[:120]
            raise fragment_http_error_for_status(
                int(response.status_code),
                "https://fragment.com",
                snippet,
            )
        return frag_http._extract_hash_from_text(response.text, "https://fragment.com")

    async def post_FragmentAPI(session, fragment_hash, headers, data):  # noqa: ANN001
        method = str((data or {}).get("method") or "request")
        url = f"{FRAGMENT_BASE_URL}/api?hash={fragment_hash}"
        cookies = _cookies_from_httpx_session(session)
        raw_timeout = getattr(session, "timeout", None)
        timeout = 20.0
        if isinstance(raw_timeout, (int, float)):
            timeout = float(raw_timeout)
        elif raw_timeout is not None:
            for attr in ("read", "pool", "timeout"):
                value = getattr(raw_timeout, attr, None)
                if isinstance(value, (int, float)) and value > 0:
                    timeout = float(value)
                    break
        async with AsyncSession(
            cookies=cookies,
            **_session_kwargs(timeout),
        ) as curl_session:
            response = await curl_session.post(url, headers=headers, data=data)
        logger.debug(
            "fragment_curl_cffi_post method=%s status=%s",
            method,
            getattr(response, "status_code", None),
        )
        return _parse_json(response, method)

    frag_http.fetch_page_ajax = fetch_page_ajax  # type: ignore[assignment]
    frag_http.fetch_fragment_hash = fetch_fragment_hash  # type: ignore[assignment]
    frag_http.post_FragmentAPI = post_FragmentAPI  # type: ignore[assignment]
    _HTTP_UTILS_PATCHED = True
    mode = "proxy" if proxy_url else "direct"
    logger.info("fragment_curl_cffi_http enabled impersonate=%s mode=%s", impersonate, mode)


def _restore_fragment_http_utils_curl() -> None:
    global _HTTP_UTILS_PATCHED
    if not _HTTP_UTILS_PATCHED:
        return
    try:
        from FragmentAPI.utils import http as frag_http
    except ImportError:
        _ORIG_FRAG_HTTP.clear()
        _HTTP_UTILS_PATCHED = False
        return

    for name, original in _ORIG_FRAG_HTTP.items():
        setattr(frag_http, name, original)
    _ORIG_FRAG_HTTP.clear()
    _HTTP_UTILS_PATCHED = False
