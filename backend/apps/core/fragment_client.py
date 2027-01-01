"""Sync bridge around async fragment-api-py (Stars / future digital goods)."""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import re
import threading
import time
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from typing import Any

from django.conf import settings

from .exceptions import ClientError

logger = logging.getLogger(__name__)

# Fragment TON-chain payment methods (library: TON_PAYMENT_METHODS).
FRAGMENT_PAYMENT_USDT = "usdt_ton"
FRAGMENT_PAYMENT_TON = "ton"
# Preferred when wallet has enough USDT (+ dust TON for gas).
FRAGMENT_PAYMENT_METHOD = FRAGMENT_PAYMENT_USDT
# Leave a little native TON so USDT jetton transfers can still pay gas.
TON_GAS_RESERVE = Decimal("0.05")
STARS_MIN = 50
STARS_MAX = 10_000_000
PREMIUM_MONTHS = frozenset({3, 6, 12})
# Redis TTL for live Fragment quotes / wallet probes (seconds).
STARS_PRICE_CACHE_TTL = 300
STARS_PRICE_LAST_GOOD_TTL = 24 * 60 * 60
PREMIUM_PRICE_CACHE_TTL = 300
PREMIUM_PRICE_LAST_GOOD_TTL = 24 * 60 * 60
WALLET_BALANCE_CACHE_TTL = 90
# Unreliable reads (TonAPI/toncenter down) are cached briefly so callers don't stampede.
WALLET_BALANCE_UNRELIABLE_TTL = 20
USDT_LAST_GOOD_KEY = "fragment:usdt_last_good_v1"
USDT_LAST_GOOD_TTL = 6 * 3600
# A last-good USDT value older than this is not trusted for spending decisions.
USDT_LAST_GOOD_TRUST_SEC = 30 * 60
STARS_PRICE_CACHE_KEY = "fragment:stars_price_v1:{qty}"
STARS_PRICE_LAST_GOOD_KEY = "fragment:stars_price_last_good_v1:{qty}"
PREMIUM_PRICE_CACHE_KEY = "fragment:premium_price_v1:{months}"
PREMIUM_PRICE_LAST_GOOD_KEY = "fragment:premium_price_last_good_v1:{months}"
WALLET_BALANCE_CACHE_KEY = "fragment:wallet_balances_v3"
# Last admin/celery session probe result — admin Activity reads this, never live on page load.
FRAGMENT_PROBE_CACHE_KEY = "fragment:session_probe_v1"
FRAGMENT_PROBE_CACHE_TTL = 30 * 60
AUTH_LOCK_KEY = "fragment:authenticate_lock"
AUTH_LOCK_TTL = 90
AUTH_POLL_TIMEOUT_SEC = 45
AUTH_COOLDOWN_KEY = "fragment:auth_cooldown"
AUTH_COOLDOWN_TTL = 10 * 60
AUTH_ALERT_KEY = "fragment:auth_required_alert"
AUTH_ALERT_TTL = 15 * 60
# Fragment API hash (homepage) — shared across Stars/Premium; skip full page GET.
FRAGMENT_HASH_CACHE_KEY = "fragment:api_hash_v1"
FRAGMENT_HASH_CACHE_TTL = 30 * 60
FRAGMENT_HASH_LAST_GOOD_KEY = "fragment:api_hash_last_good_v1"
FRAGMENT_HASH_LAST_GOOD_TTL = 6 * 3600
FRAGMENT_HASH_LOCK_KEY = "fragment:api_hash_lock"
FRAGMENT_HASH_LOCK_TTL = 25
# Recipient resolve — FE already debounces; share across quote/create for a short window.
RECIPIENT_CACHE_TTL = 90
RECIPIENT_CACHE_KEY = "fragment:stars_recipient_v1:{handle}"
# Validate path: proxy sticky sessions often need >8s for homepage hash GET.
VALIDATE_HTTP_TIMEOUT_SEC = 15.0
VALIDATE_HASH_TIMEOUT_SEC = 20.0
VALIDATE_HASH_ATTEMPTS = 3


def _note_fragment_http(method: str) -> None:
    """Lightweight hot-path counter for ops (price/hash/recipient/balance/purchase)."""
    logger.info("fragment_http_call method=%s", method)


def _run(coro):
    """Run an async coroutine from sync Django/Celery code safely."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    result: dict[str, Any] = {}
    error: list[BaseException] = []
    # Carry contextvars (fragment_broadcast guard) into the helper thread.
    ctx = contextvars.copy_context()

    def _target() -> None:
        try:
            result["value"] = ctx.run(asyncio.run, coro)
        except BaseException as exc:  # noqa: BLE001
            error.append(exc)

    thread = threading.Thread(target=_target, daemon=True)
    thread.start()
    thread.join()
    if error:
        raise error[0]
    return result.get("value")


# Library BAD_STATUS text always appends "cookies may be invalid" — even on HTTP 500.
_FRAGMENT_TRANSIENT_STATUS_RE = re.compile(
    r"http(?:\s+status)?\s*[:=]?\s*(?:50[0-9]|429|408|403)\b"
    r"|returned\s+http\s*(?:50[0-9]|429|408|403)\b",
    re.I,
)


def _is_fragment_waf_block(exc: BaseException) -> bool:
    from .outbound_proxy import FragmentHttpBlocked

    if isinstance(exc, FragmentHttpBlocked):
        return True
    code = getattr(exc, "code", None)
    if code == "FRAGMENT_BLOCKED":
        return True
    message = (str(exc) or "").lower()
    return "waf/blocked" in message or "fragment http 403" in message or "fragment http 429" in message


def _is_fragment_transient_failure(exc: BaseException) -> bool:
    """Proxy blips, WAF, 5xx, timeouts — not cookie death."""
    if _is_fragment_waf_block(exc):
        return True
    message = (str(exc) or "").lower()
    if _FRAGMENT_TRANSIENT_STATUS_RE.search(message):
        return True
    return any(
        token in message
        for token in (
            "timed out",
            "timeout",
            "curl: (28)",
            "curl: (7)",
            "curl: (35)",
            "connection reset",
            "connection refused",
            "failed to perform",
            "temporarily blocked",
        )
    )


def _is_fragment_auth_expiry(exc: BaseException) -> bool:
    """True only for real cookie/session death — not Cloudflare / 5xx / timeouts."""
    if _is_fragment_transient_failure(exc):
        return False
    name = exc.__class__.__name__
    if name in {"CookieError", "VerificationError"}:
        return True
    message = (str(exc) or "").lower()
    if "cookies may be invalid" in message:
        return True
    if "cookie" in message and "expired" in message:
        return True
    if "session is not authenticated" in message:
        return True
    # Already-mapped ClientError from a nested call.
    code = getattr(exc, "code", None)
    if code in {"FRAGMENT_AUTH_REQUIRED", "FRAGMENT_AUTH_FAILED"}:
        return True
    return False


def invalidate_fragment_hash_cache() -> None:
    """Drop cached API hash after cookie death / reauth."""
    from django.core.cache import cache

    try:
        cache.delete(FRAGMENT_HASH_CACHE_KEY)
    except Exception:  # noqa: BLE001
        pass


async def _fetch_fragment_hash_live(cookies, headers, page_url, timeout):
    """Indirection so tests can mock without importing FragmentAPI."""
    from FragmentAPI.utils.http import fetch_fragment_hash

    return await fetch_fragment_hash(cookies, headers, page_url, timeout)


async def _fragment_hash_cached(cookies, headers, page_url, timeout) -> str:
    """Return Fragment API hash, reusing Redis + single-flight to avoid homepage GET storms.

    On transient proxy timeouts, serve last-good hash when available so validate/fulfill
    can proceed instead of failing the whole recipient check.
    """
    from django.core.cache import cache

    cached = cache.get(FRAGMENT_HASH_CACHE_KEY)
    if isinstance(cached, str) and cached.strip():
        return cached.strip()

    got_lock = cache.add(FRAGMENT_HASH_LOCK_KEY, "1", timeout=FRAGMENT_HASH_LOCK_TTL)
    if not got_lock:
        for _ in range(50):
            await asyncio.sleep(0.05)
            cached = cache.get(FRAGMENT_HASH_CACHE_KEY)
            if isinstance(cached, str) and cached.strip():
                return cached.strip()
        # Lock holder stalled — fall through and fetch ourselves.

    hash_timeout = max(float(timeout or 0), VALIDATE_HASH_TIMEOUT_SEC)
    last_exc: BaseException | None = None
    fragment_hash: Any = None
    try:
        for attempt in range(VALIDATE_HASH_ATTEMPTS):
            try:
                _note_fragment_http("hash")
                fragment_hash = await _fetch_fragment_hash_live(
                    cookies, headers, page_url, hash_timeout
                )
                last_exc = None
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.warning(
                    "Fragment hash fetch failed (attempt %s): %s",
                    attempt + 1,
                    exc,
                )
                if attempt + 1 < VALIDATE_HASH_ATTEMPTS:
                    await asyncio.sleep(0.25 * (attempt + 1))
                    continue
        if last_exc is not None:
            stale = cache.get(FRAGMENT_HASH_LAST_GOOD_KEY)
            if isinstance(stale, str) and stale.strip():
                logger.warning(
                    "fragment_hash_stale_served err=%s",
                    str(last_exc)[:160],
                )
                # Soft-fill live cache briefly so concurrent validates don't stampede.
                cache.set(FRAGMENT_HASH_CACHE_KEY, stale.strip(), timeout=60)
                return stale.strip()
            invalidate_fragment_hash_cache()
            raise last_exc
    finally:
        if got_lock:
            try:
                cache.delete(FRAGMENT_HASH_LOCK_KEY)
            except Exception:  # noqa: BLE001
                pass

    if isinstance(fragment_hash, str) and fragment_hash.strip():
        value = fragment_hash.strip()
        cache.set(FRAGMENT_HASH_CACHE_KEY, value, timeout=FRAGMENT_HASH_CACHE_TTL)
        cache.set(FRAGMENT_HASH_LAST_GOOD_KEY, value, timeout=FRAGMENT_HASH_LAST_GOOD_TTL)
        return value
    invalidate_fragment_hash_cache()
    return fragment_hash or ""


def _is_post_broadcast_failure(exc: BaseException) -> bool:
    """Library errors raised after signing/sending — money may have left the wallet."""
    current: BaseException | None = exc
    for _ in range(10):
        if current is None:
            break
        name = current.__class__.__name__
        message = (str(current) or "").lower()
        if name in {"ConfirmationTimeout", "SeqnoError"}:
            return True
        if "ton may have been sent" in message or "transaction broadcast failed" in message:
            return True
        current = current.__cause__ or current.__context__
    return False


def _map_fragment_error(exc: BaseException, *, _depth: int = 0) -> ClientError:
    from .fragment_broadcast import find_client_error

    nested = find_client_error(exc)
    if nested is not None:
        return nested
    name = exc.__class__.__name__
    if _depth < 4 and name in {"UnexpectedError", "FragmentUnexpectedError"}:
        inner = exc.__cause__ or exc.__context__
        if inner is not None and inner is not exc:
            return _map_fragment_error(inner, _depth=_depth + 1)
    message = str(exc) or name
    # Must win over the transient check: "timed out" here means "sent, unconfirmed",
    # not a Cloudflare blip — falling back to another method would pay twice.
    if _is_post_broadcast_failure(exc):
        return ClientError(
            "FRAGMENT_TX_UNCONFIRMED",
            f"Fragment payment broadcast not confirmed — verifying on chain: {message[:160]}",
            502,
        )
    if _is_premium_already_subscribed_message(message):
        return ClientError(
            "PREMIUM_ALREADY_SUBSCRIBED",
            "This account is already subscribed to Telegram Premium.",
            400,
        )
    if name in {"UserNotFoundError"}:
        return ClientError("INVALID_RECIPIENT", "Telegram user not found", 400)
    if _is_fragment_transient_failure(exc):
        return ClientError(
            "FRAGMENT_BLOCKED",
            "Fragment temporarily blocked this request — try again shortly",
            502,
        )
    if _is_fragment_auth_expiry(exc):
        invalidate_fragment_hash_cache()
        return ClientError("FRAGMENT_AUTH_REQUIRED", "Fragment session expired — re-authenticate in admin", 503)
    if name in {"ConfigError"}:
        return ClientError("FRAGMENT_CONFIG", message[:200], 400)
    if name in {"WalletError", "TransactionError", "OperationError"}:
        return ClientError("FRAGMENT_FULFILL_FAILED", message[:200], 502)
    return ClientError("FRAGMENT_ERROR", message[:200], 502)


def _decode_price_cache(cached: Any) -> dict[str, Decimal] | None:
    if not isinstance(cached, dict) or cached.get("usd") is None:
        return None
    try:
        return {
            "usd": Decimal(str(cached["usd"])),
            "ton": Decimal(str(cached.get("ton") or 0)),
        }
    except (InvalidOperation, ValueError, TypeError):
        return None


def _write_price_caches(
    *,
    live_key: str,
    last_good_key: str,
    quote: dict[str, Decimal],
    live_ttl: int,
    last_good_ttl: int,
) -> None:
    from django.core.cache import cache

    payload = {"usd": str(quote["usd"]), "ton": str(quote["ton"])}
    cache.set(live_key, payload, timeout=live_ttl)
    cache.set(last_good_key, payload, timeout=last_good_ttl)


def _serve_stale_price_or_raise(
    last_good_key: str,
    exc: BaseException,
    *,
    qty: int | None = None,
) -> dict[str, Decimal]:
    from django.core.cache import cache

    stale = _decode_price_cache(cache.get(last_good_key))
    if stale is not None:
        logger.warning(
            "fragment_quote_stale_served key=%s err=%s",
            last_good_key,
            str(exc)[:160],
        )
        return stale
    # Cold qty during outage: scale from STARS_MIN last-good instead of 502.
    if qty is not None and qty != STARS_MIN:
        scaled = peek_stars_price_quote(qty)
        if scaled is not None:
            logger.warning(
                "fragment_quote_stale_scaled qty=%s from_min=%s err=%s",
                qty,
                STARS_MIN,
                str(exc)[:160],
            )
            return scaled
    if isinstance(exc, ClientError):
        raise exc
    raise _map_fragment_error(exc) from exc


def _is_premium_already_subscribed_message(raw: str | None) -> bool:
    text = (raw or "").strip().lower()
    if not text:
        return False
    return (
        "already subscribed" in text
        or "already has telegram premium" in text
        or ("already" in text and "premium" in text and "subscri" in text)
    )


def _premium_already_subscribed_error() -> ClientError:
    return ClientError(
        "PREMIUM_ALREADY_SUBSCRIBED",
        "This account is already subscribed to Telegram Premium.",
        400,
    )


def _parse_usd(value: str | float | int | None) -> Decimal:
    raw = str(value or "0").replace("$", "").replace(",", "").strip()
    if not raw:
        return Decimal("0")
    try:
        return Decimal(raw)
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _parse_ton(value: str | float | int | None) -> Decimal:
    raw = str(value or "0").replace(",", "").replace("TON", "").replace("ton", "").strip()
    if not raw:
        return Decimal("0")
    try:
        return Decimal(raw)
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _wallet_row():
    from . import partner_signer
    from .models import Wallet

    signer = partner_signer.current()
    if signer is not None:
        return signer

    return Wallet.objects.order_by("id").first()


def is_configured() -> bool:
    wallet = _wallet_row()
    if wallet is None:
        return False
    return bool((wallet.mnemonic or "").strip())


def has_session() -> bool:
    wallet = _wallet_row()
    if wallet is None:
        return False
    return bool(wallet.fragment_cookies)


def execution_ready() -> bool:
    wallet = _wallet_row()
    if wallet is None:
        return False
    return bool(wallet.can_execute_swaps() and wallet.fragment_cookies)


def _client_kwargs(*, require_cookies: bool = False) -> dict[str, Any]:
    wallet = _wallet_row()
    if wallet is None or not (wallet.mnemonic or "").strip():
        raise ClientError("FRAGMENT_NOT_CONFIGURED", "Fragment wallet is not configured", 503)
    cookies = wallet.fragment_cookies
    if require_cookies and not cookies:
        raise ClientError("FRAGMENT_AUTH_REQUIRED", "Fragment session required — authenticate in admin", 503)
    version = (wallet.wallet_version or "V5R1").strip() or "V5R1"
    # Library expects V4R2 / V5R1.
    if version.upper() in {"W5", "V5", "V5R1"}:
        version = "V5R1"
    elif version.upper() in {"V4", "V4R2"}:
        version = "V4R2"
    kwargs: dict[str, Any] = {
        "seed": wallet.mnemonic.strip(),
        "wallet_version": version,
        "stats_enabled": False,
    }
    api_key = (getattr(settings, "TONAPI_KEY", None) or "").strip()
    if api_key:
        kwargs["api_key"] = api_key
    else:
        logger.warning(
            "TONAPI_KEY is not set — Fragment uses a default TonAPI proxy; "
            "GRAM/TON balances often show as 0. Get a key at https://tonconsole.com"
        )
    if cookies:
        kwargs["cookies"] = cookies
    return kwargs


async def _with_client(fn, *, client_kwargs: dict[str, Any]):
    from FragmentAPI import FragmentClient

    from .outbound_proxy import (
        PROXY_BYPASS_TTL_SEC,
        force_proxy_bypass,
        fragment_http_proxy_patch,
        fragment_proxy_enabled,
        is_proxy_transport_failure,
    )

    proxy_wanted = fragment_proxy_enabled()

    async def _run_once():
        with fragment_http_proxy_patch():
            async with FragmentClient(**client_kwargs) as client:
                return await fn(client)

    from .fragment_broadcast import broadcast_started

    try:
        return await _run_once()
    except Exception as exc:  # noqa: BLE001
        # Re-running the whole flow after a broadcast could pay Fragment twice.
        if not proxy_wanted or broadcast_started():
            raise
        transport = is_proxy_transport_failure(exc)
        waf = _is_fragment_waf_block(exc)
        if not transport and not waf:
            raise
        # One bad DI exit / WAF on sticky IP is common — rotate sticky before giving up.
        # Do NOT arm direct bypass on WAF alone: datacenter IP often worsens Cloudflare blocks.
        logger.warning(
            "fragment_proxy_sticky_retry err=%s",
            str(exc)[:160],
        )
        try:
            return await _run_once()
        except Exception as exc2:  # noqa: BLE001
            if not is_proxy_transport_failure(exc2):
                raise
            force_proxy_bypass(
                "fragment",
                ttl_sec=PROXY_BYPASS_TTL_SEC,
                reason=f"Proxy retries failed: {exc!s}"[:200] + f" → {exc2!s}"[:120],
            )
            logger.warning(
                "fragment_proxy_bypass_direct err=%s",
                str(exc2)[:160],
            )
            return await _run_once()


def peek_stars_price_quote(quantity: int) -> dict[str, Decimal] | None:
    """Live or last-good Stars price from Redis only — never hits Fragment."""
    qty = int(quantity)
    if qty < STARS_MIN or qty > STARS_MAX:
        return None
    from django.core.cache import cache

    for key in (
        STARS_PRICE_CACHE_KEY.format(qty=qty),
        STARS_PRICE_LAST_GOOD_KEY.format(qty=qty),
    ):
        hit = _decode_price_cache(cache.get(key))
        if hit is not None:
            return hit
    base = _decode_price_cache(cache.get(STARS_PRICE_LAST_GOOD_KEY.format(qty=STARS_MIN)))
    if base is None or STARS_MIN <= 0:
        return None
    scale = Decimal(qty) / Decimal(STARS_MIN)
    return {
        "usd": (base["usd"] * scale).quantize(Decimal("0.000001")),
        "ton": (base["ton"] * scale).quantize(Decimal("0.000001")),
    }


def peek_stars_usd_price(quantity: int) -> Decimal | None:
    quote = peek_stars_price_quote(quantity)
    return quote["usd"] if quote else None


def peek_premium_usd_price(months: int) -> Decimal | None:
    months_n = int(months)
    from django.core.cache import cache

    for key in (
        PREMIUM_PRICE_CACHE_KEY.format(months=months_n),
        PREMIUM_PRICE_LAST_GOOD_KEY.format(months=months_n),
    ):
        hit = _decode_price_cache(cache.get(key))
        if hit is not None:
            return hit["usd"]
    return None


def _notify_fragment_auth_required(*, reason: str = "") -> None:
    """Ops ping only after a full auto-reauth already failed."""
    from django.core.cache import cache

    if not cache.add(AUTH_ALERT_KEY, "1", timeout=AUTH_ALERT_TTL):
        return
    extra = f" ({reason})" if reason else ""
    try:
        from .ops_alerts import enqueue_ops_alert

        enqueue_ops_alert(
            "❌ Fragment auto-login failed. Tap the Telegram login request on the "
            f"Fragment phone{extra}, or Wallet admin → Authenticate Fragment. "
            "OAuth will not be retried for 10 minutes; purchases still use existing cookies."
        )
    except Exception:  # noqa: BLE001
        logger.exception("fragment_auth_required_alert_failed")


def _try_auto_authenticate() -> None:
    """One silent Telegram OAuth attempt. Notify only if that attempt fails."""
    from django.core.cache import cache

    if cache.get(AUTH_COOLDOWN_KEY):
        raise ClientError(
            "FRAGMENT_AUTH_REQUIRED",
            "Fragment session expired — auto-login recently failed. "
            "Confirm Telegram or Authenticate in admin, then retry.",
            503,
        )
    if cache.get(AUTH_LOCK_KEY):
        raise ClientError(
            "FRAGMENT_AUTH_IN_PROGRESS",
            "Fragment login is already waiting for Telegram confirmation.",
            429,
        )
    try:
        authenticate()
        cache.delete(AUTH_COOLDOWN_KEY)
        cache.delete(AUTH_ALERT_KEY)
        logger.info("fragment_auto_login_ok")
    except ClientError as exc:
        if exc.code == "FRAGMENT_AUTH_IN_PROGRESS":
            raise
        cache.set(AUTH_COOLDOWN_KEY, exc.code or "failed", timeout=AUTH_COOLDOWN_TTL)
        _notify_fragment_auth_required(reason=exc.code or "failed")
        raise
    except Exception as exc:  # noqa: BLE001
        cache.set(AUTH_COOLDOWN_KEY, exc.__class__.__name__, timeout=AUTH_COOLDOWN_TTL)
        _notify_fragment_auth_required(reason=exc.__class__.__name__)
        raise _map_fragment_error(exc) from exc


def _run_with_client(fn, *, require_cookies: bool = False, allow_auto_auth: bool = False):
    """Build Fragment client kwargs in sync context, then run ``fn(client)`` async.

    Quotes / balances / admin probes never start OAuth (``allow_auto_auth=False``).
    Fulfillment may do exactly one full reauth when cookies are actually dead.
    Failed reauth cools down 10 minutes (OAuth only). Existing cookies are still
    used for every purchase attempt — cooldown never skips the API call.
    """
    from django.core.cache import cache

    from . import partner_signer

    # Re-auth would store a session proven with the partner seed on the StarPay wallet.
    if partner_signer.current() is not None:
        allow_auto_auth = False

    try:
        kwargs = _client_kwargs(require_cookies=require_cookies)
    except ClientError as exc:
        if exc.code != "FRAGMENT_AUTH_REQUIRED" or not allow_auto_auth:
            raise
        wallet = _wallet_row()
        if wallet is None or not (wallet.fragment_phone or "").strip():
            raise
        logger.warning("fragment_session_missing_auto_login")
        _try_auto_authenticate()
        kwargs = _client_kwargs(require_cookies=True)
    allow_auth_retry = bool(allow_auto_auth) and (require_cookies or bool(kwargs.get("cookies")))

    def _call(client_kwargs: dict[str, Any]):
        return _run(_with_client(fn, client_kwargs=client_kwargs))

    from .fragment_broadcast import broadcast_started

    try:
        return _call(kwargs)
    except Exception as exc:  # noqa: BLE001
        if not allow_auth_retry or broadcast_started() or not _is_fragment_auth_expiry(exc):
            if isinstance(exc, ClientError):
                raise
            raise _map_fragment_error(exc) from exc
        if cache.get(AUTH_COOLDOWN_KEY):
            logger.warning(
                "fragment_reauth_cooldown_skip using existing cookies err=%s",
                str(exc)[:160],
            )
            if isinstance(exc, ClientError):
                raise
            raise _map_fragment_error(exc) from exc
        logger.warning("fragment_auth_expired_retrying reason=%s", str(exc)[:160])
        try:
            _try_auto_authenticate()
        except ClientError:
            raise
        except Exception as auth_exc:  # noqa: BLE001
            raise _map_fragment_error(auth_exc) from auth_exc
        try:
            return _call(_client_kwargs(require_cookies=True))
        except ClientError as retry_exc:
            if retry_exc.code in {"FRAGMENT_AUTH_REQUIRED", "FRAGMENT_AUTH_FAILED"}:
                _notify_fragment_auth_required(reason="still_expired_after_reauth")
            raise
        except Exception as retry_exc:  # noqa: BLE001
            if _is_fragment_auth_expiry(retry_exc):
                _notify_fragment_auth_required(reason="still_expired_after_reauth")
                raise ClientError(
                    "FRAGMENT_AUTH_REQUIRED",
                    "Fragment session expired — re-authenticate in admin",
                    503,
                ) from retry_exc
            raise _map_fragment_error(retry_exc) from retry_exc


@contextmanager
def _fragment_auth_compat_patch():
    """Make fragment-api-py auth work with tonutils 2.x / ton_core key types.

    Upstream ``_generate_proof`` still assumes:
    - ``from_mnemonic(client=None, ...)`` is valid
    - ``priv_key`` / ``pub_key`` are raw bytes / hex-able

    tonutils 2.x requires ``client.network`` for V5 wallets and returns
    ``PrivateKey`` / ``PublicKey`` objects (``.as_bytes`` / ``.as_hex``).
    """
    import base64
    import hashlib
    import struct
    import time
    from types import SimpleNamespace

    from FragmentAPI.types.constants import WALLET_CLASSES
    from FragmentAPI.utils import auth as fragment_auth
    from nacl.signing import SigningKey
    from ton_core import NetworkGlobalID

    dummy = SimpleNamespace(network=NetworkGlobalID.MAINNET)
    original = fragment_auth._generate_proof

    def _generate_proof(mnemonic, wallet_version, ton_proof_payload):
        wallet_cls = WALLET_CLASSES.get(
            wallet_version.upper(),
            WALLET_CLASSES["V5R1"],
        )
        wallet, pub_key, priv_key, _ = wallet_cls.from_mnemonic(
            client=dummy,
            mnemonic=" ".join(mnemonic) if isinstance(mnemonic, list) else mnemonic,
        )

        priv_bytes = bytes(getattr(priv_key, "as_bytes", None) or priv_key)
        if len(priv_bytes) > 32:
            priv_bytes = priv_bytes[:32]
        pub_hex = getattr(pub_key, "as_hex", None) or (
            pub_key.hex() if hasattr(pub_key, "hex") else bytes(pub_key).hex()
        )

        raw_address = wallet.address.to_str(is_user_friendly=False)
        workchain, addr_hash_hex = raw_address.split(":")

        state_init_boc = wallet.state_init.serialize().to_boc()
        state_init_b64 = base64.b64encode(state_init_boc).decode("utf-8")

        domain = "fragment.com"
        timestamp = int(time.time())
        domain_bytes = domain.encode("utf-8")
        payload_bytes = ton_proof_payload.encode("utf-8")

        msg = b"ton-proof-item-v2/"
        msg += struct.pack(">i", int(workchain))
        msg += bytes.fromhex(addr_hash_hex)
        msg += struct.pack("<I", len(domain_bytes))
        msg += domain_bytes
        msg += struct.pack("<Q", timestamp)
        msg += payload_bytes

        msg_hash = hashlib.sha256(msg).digest()
        sign_payload = b"\xff\xff" + b"ton-connect" + msg_hash
        final_hash = hashlib.sha256(sign_payload).digest()

        signing_key = SigningKey(priv_bytes)
        signature = signing_key.sign(final_hash).signature
        signature_b64 = base64.b64encode(signature).decode("utf-8")

        account_data = {
            "address": raw_address,
            "chain": "-239",
            "walletStateInit": state_init_b64,
            "publicKey": pub_hex,
        }
        device_data = {
            "platform": "android",
            "appName": "Tonkeeper",
            "appVersion": "26.04.3",
            "maxProtocolVersion": 2,
            "features": [
                "SendTransaction",
                {"name": "SignData", "types": ["text", "binary", "cell"]},
                {"name": "SendTransaction", "maxMessages": 255},
            ],
        }
        proof_data = {
            "timestamp": timestamp,
            "domain": {"lengthBytes": len(domain_bytes), "value": domain},
            "payload": ton_proof_payload,
            "signature": signature_b64,
        }
        return account_data, device_data, proof_data

    fragment_auth._generate_proof = _generate_proof
    try:
        yield
    finally:
        fragment_auth._generate_proof = original


def authenticate(*, phone: str | None = None, force: bool = False) -> dict[str, str]:
    """Obtain Fragment cookies via TON wallet proof + Telegram phone/QR.

    Blocks until the phone confirms Telegram OAuth, or ``AUTH_POLL_TIMEOUT_SEC``.
    Only one authenticate may run at a time.
    """
    from django.core.cache import cache
    from FragmentAPI import FragmentClient

    wallet = _wallet_row()
    if wallet is None or not (wallet.mnemonic or "").strip():
        raise ClientError("FRAGMENT_NOT_CONFIGURED", "Fragment wallet is not configured", 503)
    if force:
        cache.delete(AUTH_COOLDOWN_KEY)
        cache.delete(AUTH_ALERT_KEY)
    if not cache.add(AUTH_LOCK_KEY, "1", timeout=AUTH_LOCK_TTL):
        raise ClientError(
            "FRAGMENT_AUTH_IN_PROGRESS",
            "Fragment login is already waiting for Telegram confirmation. "
            "Confirm it on the phone, or wait and try Authenticate again.",
            429,
        )
    version = (wallet.wallet_version or "V5R1").strip() or "V5R1"
    if version.upper() in {"W5", "V5", "V5R1"}:
        version = "V5R1"
    elif version.upper() in {"V4", "V4R2"}:
        version = "V4R2"
    phone_clean = (phone or wallet.fragment_phone or "").strip() or None
    seed = wallet.mnemonic.strip()

    async def _auth():
        with _fragment_auth_compat_patch():
            return await asyncio.wait_for(
                FragmentClient.authenticate(
                    seed=seed,
                    wallet_version=version,
                    phone=phone_clean,
                    print_qr=False,
                ),
                timeout=AUTH_POLL_TIMEOUT_SEC,
            )

    try:
        from .outbound_proxy import (
            force_proxy_bypass,
            fragment_http_proxy_patch,
            fragment_proxy_enabled,
            is_proxy_transport_failure,
        )

        proxy_wanted = fragment_proxy_enabled()
        try:
            with fragment_http_proxy_patch():
                cookies = _run(_auth())
        except Exception as exc:  # noqa: BLE001
            if not proxy_wanted or not is_proxy_transport_failure(exc):
                raise
            force_proxy_bypass("fragment", reason=f"Fragment auth via proxy: {exc!s}"[:280])
            logger.warning("fragment_proxy_bypass_direct auth err=%s", str(exc)[:160])
            with fragment_http_proxy_patch():
                cookies = _run(_auth())
    except TimeoutError as exc:
        raise ClientError(
            "FRAGMENT_AUTH_TIMEOUT",
            "Telegram did not confirm Fragment login in time. "
            "Open Authenticate again and tap Confirm in Telegram.",
            504,
        ) from exc
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _map_fragment_error(exc) from exc
    finally:
        cache.delete(AUTH_LOCK_KEY)

    if not isinstance(cookies, dict) or not cookies:
        raise ClientError("FRAGMENT_AUTH_FAILED", "Fragment authentication returned no cookies", 502)

    wallet.set_fragment_cookies(cookies)
    if phone_clean:
        wallet.fragment_phone = phone_clean
    from django.utils import timezone

    wallet.fragment_authenticated_at = timezone.now()
    wallet.save(
        update_fields=[
            "fragment_cookies_encrypted",
            "fragment_phone",
            "fragment_authenticated_at",
            "updated_at",
        ]
    )
    try:
        cache.delete(WALLET_BALANCE_CACHE_KEY)
        cache.delete(FRAGMENT_PROBE_CACHE_KEY)
        cache.delete(AUTH_COOLDOWN_KEY)
        cache.delete(AUTH_ALERT_KEY)
    except Exception:  # noqa: BLE001
        pass
    return cookies


def clear_fragment_session() -> None:
    """Drop Fragment cookies from the wallet (admin logout)."""
    wallet = _wallet_row()
    if wallet is None:
        raise ClientError("FRAGMENT_NOT_CONFIGURED", "Fragment wallet is not configured", 503)
    wallet.set_fragment_cookies(None)
    wallet.fragment_authenticated_at = None
    wallet.save(
        update_fields=[
            "fragment_cookies_encrypted",
            "fragment_authenticated_at",
            "updated_at",
        ]
    )
    try:
        from django.core.cache import cache

        cache.delete(WALLET_BALANCE_CACHE_KEY)
        cache.delete(FRAGMENT_PROBE_CACHE_KEY)
    except Exception:  # noqa: BLE001
        pass
    try:
        from .readiness import invalidate_readiness_cache

        invalidate_readiness_cache()
    except Exception:  # noqa: BLE001
        pass


def _read_usdt_onchain(address: str) -> tuple[Decimal | None, str]:
    """``(usdt, source)``; ``usdt`` is None when no source could be read reliably.

    fragment-api-py matches symbol ``"USDT"`` and misses TonAPI's ``"USD₮"``, and it
    swallows jetton errors as 0 — its value is never used. A TonAPI zero is only
    believed when toncenter independently agrees (indexer glitches report 0 too).
    """
    from . import ton_chain

    primary: Decimal | None = None
    try:
        primary = ton_chain.tonapi_usdt_balance(address)
    except ton_chain.ChainUnavailable as exc:
        logger.warning("fragment_usdt_tonapi_unavailable err=%s", str(exc)[:160])
    if primary is not None and primary > 0:
        return primary, "tonapi"

    secondary: Decimal | None = None
    try:
        secondary = ton_chain.toncenter_usdt_balance(address)
    except ton_chain.ChainUnavailable as exc:
        logger.warning("fragment_usdt_toncenter_unavailable err=%s", str(exc)[:160])
    if secondary is not None and secondary > 0:
        if primary is not None:
            logger.warning("fragment_usdt_tonapi_zero_contradicted toncenter=%s", secondary)
        return secondary, "toncenter"
    if primary is not None and secondary is not None:
        return Decimal("0"), "tonapi+toncenter"
    return None, "unavailable"


def _remember_usdt(value: Decimal) -> None:
    from django.core.cache import cache

    cache.set(
        USDT_LAST_GOOD_KEY,
        {"usdt": str(value), "at": int(time.time())},
        timeout=USDT_LAST_GOOD_TTL,
    )


def _last_good_usdt() -> tuple[Decimal, int] | None:
    from django.core.cache import cache

    row = cache.get(USDT_LAST_GOOD_KEY)
    if not isinstance(row, dict):
        return None
    try:
        return Decimal(str(row.get("usdt") or 0)), max(0, int(time.time()) - int(row.get("at") or 0))
    except (InvalidOperation, ValueError, TypeError):
        return None


def usdt_balance_reliable(balances: dict[str, Any] | None) -> bool:
    """False when ``balance_usdt`` is a fallback guess, not a fresh on-chain read."""
    return bool((balances or {}).get("usdt_reliable", True))


def _decode_balances(cached: dict[str, Any]) -> dict[str, Any]:
    return {
        "balance_ton": Decimal(str(cached.get("balance_ton") or 0)),
        "balance_gram": Decimal(str(cached.get("balance_gram") or cached.get("balance_ton") or 0)),
        "balance_usdt": Decimal(str(cached.get("balance_usdt") or 0)),
        "address": str(cached.get("address") or ""),
        "usdt_reliable": bool(cached.get("usdt_reliable", True)),
        "usdt_source": str(cached.get("usdt_source") or ""),
        "usdt_age_sec": int(cached.get("usdt_age_sec") or 0),
    }


def peek_wallet_balances() -> dict[str, Any] | None:
    """Cached Fragment balances only — never hits Fragment/TonAPI (admin page load)."""
    from django.core.cache import cache

    from . import partner_signer

    # The cache holds StarPay balances only.
    if partner_signer.current() is not None:
        return None
    try:
        cached = cache.get(WALLET_BALANCE_CACHE_KEY)
    except Exception:  # noqa: BLE001
        return None
    if isinstance(cached, dict) and "balance_usdt" in cached:
        try:
            return _decode_balances(cached)
        except (InvalidOperation, ValueError, TypeError):
            return None
    return None


def peek_session_probe() -> dict[str, Any] | None:
    """Last Check/probe result from Redis, if any."""
    from django.core.cache import cache

    try:
        cached = cache.get(FRAGMENT_PROBE_CACHE_KEY)
    except Exception:  # noqa: BLE001
        return None
    return cached if isinstance(cached, dict) else None


def remember_session_probe(*, ok: bool, code: str = "", reason: str = "") -> None:
    from django.core.cache import cache

    try:
        cache.set(
            FRAGMENT_PROBE_CACHE_KEY,
            {
                "ok": bool(ok),
                "code": (code or "")[:64],
                "reason": (reason or "")[:160],
                "at": int(time.time()),
            },
            timeout=FRAGMENT_PROBE_CACHE_TTL,
        )
    except Exception:  # noqa: BLE001
        logger.exception("fragment_probe_cache_set_failed")


def get_wallet_balances() -> dict[str, Any]:
    """Live Fragment wallet balances.

    ``balance_ton`` / ``balance_gram`` are the same native coin (TON rebranded to GRAM).
    ``balance_usdt`` is the official USDT jetton on that wallet (not ledger).
    ``usdt_reliable`` is False when on-chain sources failed and ``balance_usdt`` is the
    last good value (``usdt_source="last_good"``) or unknown (``"unavailable"``, 0).
    Never act on an unreliable zero — see ``usdt_balance_reliable``.
    """
    from django.core.cache import cache

    cached = peek_wallet_balances()
    if cached is not None:
        return cached

    async def _fn(client):
        info = await client.get_wallet()
        return {
            "balance_ton": Decimal(str(getattr(info, "balance_ton", 0) or 0)),
            "address": str(getattr(info, "address", "") or "").strip(),
        }

    try:
        _note_fragment_http("balance")
        native_info = _run_with_client(_fn, require_cookies=False)
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _map_fragment_error(exc) from exc

    native = native_info["balance_ton"]
    address = native_info["address"]
    usdt, source = _read_usdt_onchain(address) if address else (None, "unavailable")
    reliable = usdt is not None
    age = 0
    from . import partner_signer

    scoped = partner_signer.current() is not None
    if reliable:
        if not scoped:
            _remember_usdt(usdt)
    else:
        last_good = None if scoped else _last_good_usdt()
        if last_good is not None:
            usdt, age = last_good
            source = "last_good"
        else:
            usdt = Decimal("0")
        logger.warning(
            "fragment_usdt_unreliable source=%s fallback=%s age=%ss",
            source,
            usdt,
            age,
        )

    result = {
        "balance_ton": native,
        "balance_gram": native,  # alias after TON→GRAM rebrand
        "balance_usdt": usdt,
        "address": address,
        "usdt_reliable": reliable,
        "usdt_source": source,
        "usdt_age_sec": age,
    }
    if not scoped:
        cache.set(
            WALLET_BALANCE_CACHE_KEY,
            {**result, **{k: str(result[k]) for k in ("balance_ton", "balance_gram", "balance_usdt")}},
            timeout=WALLET_BALANCE_CACHE_TTL if reliable else WALLET_BALANCE_UNRELIABLE_TTL,
        )
    return result


def probe_fragment_session() -> dict[str, Any]:
    """Live cookie probe: ``searchStarsRecipient`` with require_cookies, no OAuth.

    Hash-only GET can succeed on a login wall. A cookies-required API POST is what
    purchases actually need. ``@telegram`` is a stable query — not-found still means
    the session was accepted.
    """
    wallet = _wallet_row()
    if wallet is None or not (wallet.mnemonic or "").strip():
        result = {
            "ok": False,
            "code": "FRAGMENT_NOT_CONFIGURED",
            "reason": "Fragment wallet is not configured",
        }
        remember_session_probe(ok=False, code=result["code"], reason=result["reason"])
        return result
    if not wallet.fragment_cookies:
        result = {
            "ok": False,
            "code": "FRAGMENT_AUTH_REQUIRED",
            "reason": "Not authenticated — use Authenticate in admin",
        }
        remember_session_probe(ok=False, code=result["code"], reason=result["reason"])
        return result

    async def _fn(client):
        import httpx
        from FragmentAPI.types.constants import STARS_PAGE
        from FragmentAPI.utils.http import build_headers, post_FragmentAPI

        cookies = client._require_cookies()
        headers = build_headers(STARS_PAGE)
        fragment_hash = await _fragment_hash_cached(
            cookies,
            headers,
            STARS_PAGE,
            getattr(client, "timeout", 20.0),
        )
        if not fragment_hash:
            raise ClientError(
                "FRAGMENT_AUTH_REQUIRED",
                "Fragment session expired — re-authenticate in admin",
                503,
            )
        _note_fragment_http("probe_recipient")
        async with httpx.AsyncClient(
            cookies=cookies,
            timeout=getattr(client, "timeout", 20.0),
        ) as session:
            result = await post_FragmentAPI(
                session,
                fragment_hash,
                headers,
                {
                    "method": "searchStarsRecipient",
                    "query": "@telegram",
                    "quantity": "",
                },
            )
        if not isinstance(result, dict):
            raise ClientError("FRAGMENT_ERROR", "Fragment session probe returned an invalid payload", 502)
        err = str(result.get("error") or "").strip().lower()
        if err and any(token in err for token in ("log in", "login", "cookie", "unauthorized", "auth")):
            raise ClientError(
                "FRAGMENT_AUTH_REQUIRED",
                "Fragment session expired — re-authenticate in admin",
                503,
            )
        return True

    try:
        _run_with_client(_fn, require_cookies=True, allow_auto_auth=False)
        result = {"ok": True, "code": "", "reason": ""}
    except ClientError as exc:
        result = {
            "ok": False,
            "code": exc.code or "FRAGMENT_ERROR",
            "reason": (exc.client_message or str(exc))[:200],
        }
    except Exception as exc:  # noqa: BLE001
        mapped = _map_fragment_error(exc)
        result = {
            "ok": False,
            "code": mapped.code,
            "reason": (mapped.client_message or str(mapped))[:200],
        }
    remember_session_probe(
        ok=bool(result.get("ok")),
        code=str(result.get("code") or ""),
        reason=str(result.get("reason") or ""),
    )
    return result


# Fragment HTML historically used icon-ton + $; now often icon-usd + icon-ton/gram.
_NATIVE_PRICE_RE = re.compile(
    r"icon-before\s+icon-(?:ton|gram)[^>]*>\s*([0-9][^<]*?)"
    r'(?:<span class="mini-frac">([^<]*)</span>)?',
    re.DOTALL | re.IGNORECASE,
)
_USD_ICON_RE = re.compile(
    r"icon-before\s+icon-usd[^>]*>\s*([0-9][0-9.,]*)",
    re.IGNORECASE,
)
_USD_PRICE_RE = re.compile(
    r"(?:&#036;|\$)\s*([0-9][0-9.,]*)",
    re.IGNORECASE,
)
_STARS_PACKAGE_RE = re.compile(
    r'<input[^>]*name="stars"[^>]*value="(\d+)"[^>]*>.*?'
    r"(?:icon-before\s+icon-usd[^>]*>\s*([0-9][0-9.,]*)|"
    r"(?:&#036;|\$)\s*([0-9][0-9.,]*))"
    r".*?"
    r"icon-before\s+icon-(?:ton|gram)[^>]*>\s*([^<]+?)\s*<",
    re.DOTALL | re.IGNORECASE,
)


def _parse_stars_cur_price(html: str) -> tuple[Decimal, Decimal]:
    """Parse native (TON/GRAM) + USD from Fragment ``cur_price`` HTML."""
    raw = html or ""
    ton = Decimal("0")
    usd = Decimal("0")

    usd_icon = _USD_ICON_RE.search(raw)
    if usd_icon:
        usd = _parse_usd(usd_icon.group(1))
    else:
        usd_m = _USD_PRICE_RE.search(raw)
        if usd_m:
            usd = _parse_usd(usd_m.group(1))

    native_m = _NATIVE_PRICE_RE.search(raw)
    if native_m:
        integer_part = native_m.group(1).strip().replace(",", "")
        frac_part = (native_m.group(2) or "").strip()
        ton = _parse_ton(f"{integer_part}{frac_part}")

    # Some payloads put a bare USD amount without $ / icon-usd (rare).
    if usd <= 0:
        bare = re.search(
            r"(?:usd_price|usd|price)[\"'\s:=]+([0-9]+(?:\.[0-9]+)?)",
            raw,
            re.IGNORECASE,
        )
        if bare:
            usd = _parse_usd(bare.group(1))

    return usd, ton


def _price_from_packages_html(html: str, quantity: int) -> tuple[Decimal, Decimal] | None:
    packages: list[tuple[int, Decimal, Decimal]] = []
    for m in _STARS_PACKAGE_RE.finditer(html or ""):
        stars = int(m.group(1))
        usd_raw = (m.group(2) or m.group(3) or "").strip().replace(",", "")
        ton_raw = re.sub(r"<[^>]+>", ".", m.group(4) or "").replace(",", "").replace(" ", "")
        usd = _parse_usd(usd_raw)
        ton = _parse_ton(ton_raw)
        if stars > 0 and usd > 0:
            packages.append((stars, usd, ton))
    if not packages:
        return None

    exact = next((p for p in packages if p[0] == quantity), None)
    if exact:
        return exact[1], exact[2]

    # Nearest package → scale per-star (Fragment packages are linear-ish).
    packages.sort(key=lambda p: abs(p[0] - quantity))
    base_stars, base_usd, base_ton = packages[0]
    scale = Decimal(quantity) / Decimal(base_stars)
    return (
        (base_usd * scale).quantize(Decimal("0.000001")),
        (base_ton * scale).quantize(Decimal("0.000001")) if base_ton > 0 else Decimal("0"),
    )


def get_stars_price_quote(quantity: int) -> dict[str, Decimal]:
    """USD + native (TON/GRAM) price for a Stars quantity (Fragment Full Mode)."""
    qty = int(quantity)
    if qty < STARS_MIN or qty > STARS_MAX:
        raise ClientError(
            "AMOUNT_OUT_OF_RANGE",
            f"Stars amount must be between {STARS_MIN} and {STARS_MAX}",
            400,
        )

    from django.core.cache import cache

    cache_key = STARS_PRICE_CACHE_KEY.format(qty=qty)
    last_good_key = STARS_PRICE_LAST_GOOD_KEY.format(qty=qty)
    cached = _decode_price_cache(cache.get(cache_key))
    if cached is not None:
        return cached

    # During proxy bypass / warm-app storms, prefer last-good over a cold live miss.
    try:
        from .outbound_proxy import is_proxy_bypassed

        if is_proxy_bypassed("fragment"):
            peeked = peek_stars_price_quote(qty)
            if peeked is not None:
                logger.info("fragment_quote_bypass_peek qty=%s", qty)
                return peeked
    except Exception:  # noqa: BLE001
        pass

    async def _fn(client):
        import httpx
        from FragmentAPI.types.constants import STARS_PAGE
        from FragmentAPI.utils.http import build_headers, fetch_page_ajax, post_FragmentAPI

        cookies = client._require_cookies()
        headers = build_headers(STARS_PAGE)
        fragment_hash = await _fragment_hash_cached(
            cookies,
            headers,
            STARS_PAGE,
            client.timeout,
        )
        _note_fragment_http("price_stars")
        async with httpx.AsyncClient(cookies=cookies, timeout=client.timeout) as session:
            result = await post_FragmentAPI(
                session,
                fragment_hash,
                headers,
                {
                    "stars": "0",
                    "quantity": str(qty),
                    "method": "updateStarsPrices",
                },
            )

        if not isinstance(result, dict):
            raise ClientError("QUOTE_UNAVAILABLE", "Fragment returned an invalid Stars price payload", 503)

        cur = result.get("cur_price")
        usd = Decimal("0")
        ton = Decimal("0")

        if isinstance(cur, dict):
            usd = _parse_usd(
                cur.get("usd")
                or cur.get("usd_price")
                or cur.get("price_usd")
                or cur.get("dollar_price")
            )
            ton = _parse_ton(
                cur.get("ton")
                or cur.get("gram")
                or cur.get("ton_price")
                or cur.get("gram_price")
                or cur.get("price_ton")
            )
        elif isinstance(cur, (int, float, Decimal)):
            usd = _parse_usd(cur)
        elif isinstance(cur, str) and cur.strip():
            usd, ton = _parse_stars_cur_price(cur)

        if usd <= 0:
            # Same response often includes options_html with package prices.
            options_html = result.get("options_html") or ""
            if isinstance(options_html, str) and options_html.strip():
                packed = _price_from_packages_html(options_html, qty)
                if packed:
                    usd, ton = packed
                elif not ton:
                    # options may still expose icon-usd somewhere.
                    usd2, ton2 = _parse_stars_cur_price(options_html)
                    if usd2 > 0:
                        usd, ton = usd2, ton2

        if usd <= 0:
            # Fallback: stars package list on the page.
            try:
                page = await fetch_page_ajax(cookies, headers, STARS_PAGE, client.timeout)
                page_html = (page or {}).get("h") or ""
                packed = _price_from_packages_html(page_html, qty)
                if packed:
                    usd, ton = packed
            except Exception as exc:  # noqa: BLE001
                logger.warning("stars_package_fallback_failed qty=%s: %s", qty, exc)

        if usd <= 0:
            snippet = ""
            if isinstance(cur, str):
                snippet = cur[:400]
            elif cur is not None:
                snippet = str(cur)[:400]
            logger.warning(
                "stars_price_empty qty=%s keys=%s cur_price=%r",
                qty,
                sorted(result.keys()),
                snippet,
            )
            raise ClientError("QUOTE_UNAVAILABLE", "Fragment returned an empty Stars price", 503)

        return {
            "usd": usd.quantize(Decimal("0.000001")),
            "ton": ton.quantize(Decimal("0.000001")),
        }

    try:
        quote = _run_with_client(_fn, require_cookies=True)
    except ClientError as exc:
        return _serve_stale_price_or_raise(last_good_key, exc, qty=qty)
    except Exception as exc:  # noqa: BLE001
        return _serve_stale_price_or_raise(last_good_key, exc, qty=qty)

    out = {"usd": Decimal(quote["usd"]), "ton": Decimal(quote["ton"])}
    _write_price_caches(
        live_key=cache_key,
        last_good_key=last_good_key,
        quote=out,
        live_ttl=STARS_PRICE_CACHE_TTL,
        last_good_ttl=STARS_PRICE_LAST_GOOD_TTL,
    )
    return out


def get_stars_usd_price(quantity: int) -> Decimal:
    """USD price for a Stars quantity (Fragment Full Mode)."""
    return get_stars_price_quote(quantity)["usd"]


def get_wallet_balances_for_payment() -> dict[str, Any]:
    """``get_wallet_balances`` where a transient read failure is "unknown", not "empty"."""
    try:
        return get_wallet_balances()
    except ClientError as exc:
        if exc.code in {"FRAGMENT_BLOCKED", "FRAGMENT_ERROR"}:
            raise ClientError(
                "TREASURY_BALANCE_UNKNOWN",
                f"Fragment wallet balance unreadable: {(exc.client_message or exc.code)[:200]}",
                503,
            ) from exc
        raise


def _methods_when_usdt_unknown(
    bal: dict[str, Any],
    *,
    usdt: Decimal,
    ton: Decimal,
    need_u: Decimal,
    need_t: Decimal,
) -> list[str]:
    """USDT could not be read on-chain: never report "underfunded" on a guess.

    A USDT jetton transfer over the real balance bounces after broadcast, so USDT is
    only used when a recent last-good read covers the order with margin. Otherwise pay
    in native TON when it covers, else raise a retryable code that does not trigger
    a Binance top-up.
    """
    age = int(bal.get("usdt_age_sec") or 0)
    trusted_last_good = (
        str(bal.get("usdt_source") or "") == "last_good"
        and age <= USDT_LAST_GOOD_TRUST_SEC
        and need_u > 0
        and usdt >= need_u * Decimal("1.05")
        and ton >= TON_GAS_RESERVE
    )
    methods: list[str] = []
    if trusted_last_good:
        methods.append(FRAGMENT_PAYMENT_USDT)
    if need_t > 0 and ton >= need_t + TON_GAS_RESERVE:
        methods.append(FRAGMENT_PAYMENT_TON)
    if not methods:
        raise ClientError(
            "TREASURY_BALANCE_UNKNOWN",
            (
                "Fragment USDT balance could not be read (TonAPI/toncenter unavailable); "
                f"last known USDT={usdt} ({age}s old), GRAM/TON={ton}. Retrying shortly."
            ),
            503,
        )
    logger.warning(
        "payment_methods_usdt_unknown methods=%s last_good=%s age=%ss ton=%s need_usdt=%s need_ton=%s",
        methods,
        usdt,
        age,
        ton,
        need_u,
        need_t,
    )
    return methods


def payment_methods_to_try(
    *,
    need_usdt: Decimal,
    need_ton: Decimal | None = None,
    balances: dict[str, Any] | None = None,
) -> list[str]:
    """Ordered Fragment payment methods based on live wallet balances.

    Prefer ``usdt_ton`` when USDT covers the Stars USD quote (and a little native
    GRAM/TON remains for gas). Otherwise spend native ``ton`` (same coin wallets
    show as GRAM after the rebrand).
    """
    bal = balances if balances is not None else get_wallet_balances_for_payment()
    usdt = Decimal(str(bal.get("balance_usdt") or 0))
    # Native coin: FragmentAPI still exposes balance_ton; UI may label it GRAM.
    ton = Decimal(str(bal.get("balance_ton") or bal.get("balance_gram") or 0))
    need_u = Decimal(need_usdt or 0)
    need_t = Decimal(need_ton or 0)

    if not usdt_balance_reliable(bal):
        return _methods_when_usdt_unknown(bal, usdt=usdt, ton=ton, need_u=need_u, need_t=need_t)

    methods: list[str] = []
    can_usdt = need_u > 0 and usdt >= need_u and ton >= TON_GAS_RESERVE
    # If Fragment quote omitted native price (HTML rebrand), still allow ton when
    # the wallet clearly holds native GRAM/TON and USDT cannot cover.
    can_ton = ton >= TON_GAS_RESERVE and (
        (need_t > 0 and ton >= need_t) or (need_t <= 0 and usdt < need_u)
    )

    if can_usdt:
        methods.append(FRAGMENT_PAYMENT_USDT)
    if can_ton and FRAGMENT_PAYMENT_TON not in methods:
        methods.append(FRAGMENT_PAYMENT_TON)

    # Soft fallbacks when quotes/balances are borderline (race / dust / rebrand).
    # Do NOT attempt a method that is clearly under the quoted need — that only
    # produces opaque FRAGMENT_FULFILL_FAILED after a Fragment round-trip.
    if not methods:
        if need_u > 0 and usdt >= need_u and ton >= TON_GAS_RESERVE:
            methods.append(FRAGMENT_PAYMENT_USDT)
        elif usdt > 0 and ton >= TON_GAS_RESERVE and need_u <= 0:
            methods.append(FRAGMENT_PAYMENT_USDT)
        if need_t > 0 and ton >= need_t:
            methods.append(FRAGMENT_PAYMENT_TON)
        elif need_t <= 0 and ton >= TON_GAS_RESERVE and usdt < need_u:
            methods.append(FRAGMENT_PAYMENT_TON)

    if not methods:
        from . import partner_signer

        owner = "Partner" if partner_signer.current() is not None else "Fragment"
        raise ClientError(
            "TREASURY_NOT_FUNDED",
            (
                f"{owner} wallet underfunded: "
                f"USDT={usdt} (need {need_u}), GRAM/TON={ton}"
                + (f" (need {need_t})" if need_t > 0 else "")
                + " — fund the Fragment.com wallet (not only the app ledger)"
            ),
            503,
        )

    # Prefer native only when USDT on-chain cannot cover the quote AND native
    # actually covers need_ton. Never append a TON retry that is already known
    # to be underfunded — that yields opaque FRAGMENT_FULFILL_FAILED after a
    # Fragment round-trip (e.g. "1.82 TON available, 2.26 required") even when
    # USDT would have paid the order.
    if (
        usdt < need_u
        and FRAGMENT_PAYMENT_TON in methods
        and methods[0] != FRAGMENT_PAYMENT_TON
    ):
        methods = [FRAGMENT_PAYMENT_TON] + [m for m in methods if m != FRAGMENT_PAYMENT_TON]

    if (
        methods
        and methods[0] == FRAGMENT_PAYMENT_USDT
        and need_t > 0
        and ton >= need_t
        and FRAGMENT_PAYMENT_TON not in methods
    ):
        methods.append(FRAGMENT_PAYMENT_TON)

    logger.info(
        "fragment_payment_methods usdt=%s need_usdt=%s gram_ton=%s need_ton=%s -> %s",
        usdt,
        need_u,
        ton,
        need_t,
        methods,
    )
    return methods


def _photo_url_from_fragment_html(photo_html: str | None) -> str | None:
    """Extract URL or inline ``data:image/svg+xml`` from Fragment ``found.photo`` HTML."""
    raw = str(photo_html or "").strip()
    if not raw:
        return None
    photo_match = re.search(r"""src=['"]([^'"]+)['"]""", raw, re.I)
    url = (photo_match.group(1) if photo_match else raw).strip()
    if not url:
        return None
    lower = url.lower()
    if url.startswith("//"):
        return f"https:{url}"
    if lower.startswith("data:") or lower.startswith("http://") or lower.startswith("https://"):
        return url
    return None


def _recipient_photo_fields(photo_url: str | None) -> tuple[str | None, bool]:
    from .photo_urls import is_inline_placeholder_photo_url

    url = (photo_url or "").strip() or None
    return url, is_inline_placeholder_photo_url(url)


def _enrich_stars_recipient_payload(payload: dict[str, Any]) -> dict[str, Any]:
    url = payload.get("photo_url")
    if "photo_is_placeholder" not in payload:
        _, placeholder = _recipient_photo_fields(url if isinstance(url, str) else None)
        payload = {**payload, "photo_is_placeholder": placeholder}
    return payload


def cached_stars_recipient(username: str) -> dict[str, Any] | None:
    """Hot Redis entry for a handle (``RECIPIENT_CACHE_TTL``) — no Fragment HTTP."""
    from django.core.cache import cache

    handle = normalize_username(username)
    if not handle:
        return None
    cache_key = RECIPIENT_CACHE_KEY.format(handle=handle.lower())
    cached = cache.get(cache_key)
    if isinstance(cached, dict) and cached.get("recipient"):
        return _enrich_stars_recipient_payload(cached)
    return None


def invalidate_stars_recipient_cache(username: str) -> None:
    """Drop cached Fragment recipient row (e.g. initData userpic revision changed)."""
    from django.core.cache import cache

    handle = normalize_username(username)
    if not handle:
        return
    try:
        cache.delete(RECIPIENT_CACHE_KEY.format(handle=handle.lower()))
    except Exception:  # noqa: BLE001
        logger.debug("invalidate_stars_recipient_cache_failed handle=%s", handle, exc_info=True)


def validate_stars_recipient(username: str) -> dict[str, Any]:
    """Resolve a Telegram Stars recipient via Fragment (name + photo).

    Fragment intermittently returns empty payloads (e.g. Cloudflare 522) for
    valid usernames — we retry and try both ``@user`` / ``user`` query forms.
    Does not start OAuth (fail-fast AUTH) so blur-validate stays snappy.
    """
    from django.core.cache import cache

    handle = normalize_username(username)
    cached = cached_stars_recipient(handle)
    if cached is not None:
        return cached
    cache_key = RECIPIENT_CACHE_KEY.format(handle=handle.lower())

    # Premium-service always queries with @; bare handle also works when healthy.
    queries = (f"@{handle}", handle)
    http_timeout = VALIDATE_HTTP_TIMEOUT_SEC

    async def _fn(client):
        import httpx
        from FragmentAPI.types.constants import STARS_PAGE
        from FragmentAPI.utils.http import build_headers, post_FragmentAPI

        cookies = client._require_cookies()
        headers = build_headers(STARS_PAGE)
        last_fragment_error = ""

        for attempt in range(2):
            try:
                fragment_hash = await _fragment_hash_cached(
                    cookies,
                    headers,
                    STARS_PAGE,
                    http_timeout,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Fragment hash unavailable (attempt %s): %s", attempt + 1, exc)
                if attempt < 1:
                    await asyncio.sleep(0.2)
                    continue
                raise

            _note_fragment_http("recipient")
            async with httpx.AsyncClient(cookies=cookies, timeout=http_timeout) as session:
                for query in queries:
                    try:
                        result = await post_FragmentAPI(
                            session,
                            fragment_hash,
                            headers,
                            {
                                "method": "searchStarsRecipient",
                                "query": query,
                                "quantity": "",
                            },
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "Fragment searchStarsRecipient failed for %s (attempt %s): %s",
                            query,
                            attempt + 1,
                            exc,
                        )
                        last_fragment_error = str(exc)[:200]
                        continue

                    if not isinstance(result, dict):
                        continue

                    err = str(result.get("error") or "").strip()
                    if err:
                        last_fragment_error = err
                        # Hard "not a user" from Fragment — try alternate query form.
                        continue

                    found = result.get("found") or {}
                    recipient = found.get("recipient") or ""
                    if not recipient:
                        # Empty payload (often after 5xx / CF blips) — retry.
                        continue

                    photo_html = found.get("photo") or found.get("photo_url") or ""
                    photo_url = _photo_url_from_fragment_html(str(photo_html))
                    photo_url, photo_is_placeholder = _recipient_photo_fields(photo_url)

                    return {
                        "username": handle,
                        "name": (found.get("name") or "").strip(),
                        "recipient": recipient,
                        "photo_url": photo_url,
                        "photo_is_placeholder": photo_is_placeholder,
                        "myself": bool(found.get("myself")),
                    }

            if attempt < 1:
                await asyncio.sleep(0.3)

        if last_fragment_error:
            logger.info(
                "Fragment recipient lookup failed for @%s: %s",
                handle,
                last_fragment_error,
            )
        return None

    try:
        found = _run_with_client(_fn, require_cookies=True, allow_auto_auth=False)
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _map_fragment_error(exc) from exc

    if not found:
        raise ClientError("INVALID_RECIPIENT", "Telegram user not found", 400)
    found = _enrich_stars_recipient_payload(found)
    try:
        cache.set(cache_key, found, timeout=RECIPIENT_CACHE_TTL)
    except Exception:  # noqa: BLE001
        pass
    return found


_NO_FALLBACK_CODES = frozenset(
    {
        "INVALID_RECIPIENT",
        "FRAGMENT_AUTH_REQUIRED",
        "FRAGMENT_NOT_CONFIGURED",
        "FRAGMENT_CONFIG",
        "AMOUNT_OUT_OF_RANGE",
        "QUOTE_UNAVAILABLE",
        "TREASURY_NOT_FUNDED",
        "TREASURY_BALANCE_UNKNOWN",
        "FRAGMENT_TX_UNCONFIRMED",
        "FRAGMENT_TX_ALREADY_BROADCAST",
        "FRAGMENT_TX_NO_CLAIM",
    }
)


def _fallback_unsafe() -> bool:
    """A broadcast happened in this attempt — another payment method could pay twice."""
    from .fragment_broadcast import broadcast_started

    return broadcast_started()


def fragment_show_sender() -> bool:
    """Whether Fragment should reveal the buyer. Anonymous (default) → False."""
    from .models import AppConfigSingleton

    row = (
        AppConfigSingleton.objects.filter(singleton_key="default")
        .only("fragment_send_anonymous")
        .first()
    )
    anonymous = True if row is None else bool(row.fragment_send_anonymous)
    return not anonymous


def _purchase_stars_once(
    *,
    fragment_username: str,
    handle: str,
    qty: int,
    payment_method: str,
    show_sender: bool,
) -> dict[str, Any]:
    async def _fn(client):
        result = await client.purchase_stars(
            fragment_username,
            qty,
            show_sender=bool(show_sender),
            payment_method=payment_method,
        )
        return {
            "transaction_id": getattr(result, "transaction_id", "") or "",
            "username": getattr(result, "username", handle) or handle,
            "amount": int(getattr(result, "amount", qty) or qty),
            "payment_method": getattr(result, "payment_method", payment_method) or payment_method,
            "raw_type": result.__class__.__name__,
        }

    from . import fragment_broadcast

    fragment_broadcast.install()
    try:
        return _run_with_client(_fn, require_cookies=True, allow_auto_auth=True)
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _map_fragment_error(exc) from exc


def purchase_stars(
    *,
    username: str,
    quantity: int,
    payment_method: str | None = None,
    need_usdt: Decimal | None = None,
) -> dict[str, Any]:
    """Buy Stars on Fragment, spending USDT and/or native TON from the wallet.

    When ``payment_method`` is omitted, picks ``usdt_ton`` if the wallet has
    enough USDT, otherwise ``ton`` (native TON / GRAM balance). If the first
    method fails with a wallet/fulfill error, retries the other funded method.
    """
    handle = normalize_username(username)
    qty = int(quantity)
    # Fragment purchase path is more reliable with the @ prefix (premium-service).
    fragment_username = f"@{handle}"

    if payment_method:
        methods = [payment_method]
    else:
        quote = get_stars_price_quote(qty)
        methods = payment_methods_to_try(
            need_usdt=Decimal(need_usdt if need_usdt is not None else quote["usd"]),
            need_ton=quote["ton"],
        )

    show_sender = fragment_show_sender()
    last_exc: ClientError | None = None
    for method in methods:
        try:
            result = _purchase_stars_once(
                fragment_username=fragment_username,
                handle=handle,
                qty=qty,
                payment_method=method,
                show_sender=show_sender,
            )
            result["payment_method"] = method
            result["attempted_methods"] = list(methods)
            result["show_sender"] = show_sender
            return result
        except ClientError as exc:
            last_exc = exc
            if exc.code in _NO_FALLBACK_CODES or _fallback_unsafe():
                raise
            if method == methods[-1]:
                raise
            logger.warning(
                "purchase_stars method=%s failed (%s): %s — trying next %s",
                method,
                exc.code,
                exc.client_message,
                methods[methods.index(method) + 1 :],
            )

    assert last_exc is not None
    raise last_exc


def validate_premium_months(months: int) -> int:
    value = int(months)
    if value not in PREMIUM_MONTHS:
        raise ClientError(
            "AMOUNT_OUT_OF_RANGE",
            "Premium duration must be 3, 6, or 12 months",
            400,
        )
    return value


# Fragment moved the gift form off `/premium` (landing) onto `/premium/gift`.
# fragment-api-py's get_premium_prices() still scrapes PREMIUM_PAGE → 0 options.
_PREMIUM_OPTION_RE = re.compile(
    r'<input[^>]*name="months"[^>]*value="(\d+)"[^>]*>.*?'
    r'<div class="tm-form-radio-label">\s*'
    r'<div class="tm-radio-label">([^<]*?)'
    r"(?:<span[^>]*>([^<]*)</span>)?</div>\s*"
    r'<div class="tm-value icon-before icon-(?:ton|gram)">'
    r"([^<]+(?:<span class=\"mini-frac\">[^<]*</span>)?)"
    r"</div>\s*"
    r'<div class="tm-radio-desc">'
    r"(?:&#036;|\$)\s*([^<]+)</div>",
    re.DOTALL | re.IGNORECASE,
)


def _parse_premium_options_html(html: str) -> list[dict[str, Any]]:
    """Parse Premium gift duration options (USD + native) from Fragment HTML."""
    options: list[dict[str, Any]] = []
    for m in _PREMIUM_OPTION_RE.finditer(html or ""):
        months = int(m.group(1))
        ton_raw = re.sub(r"<[^>]+>", "", m.group(4) or "").replace(",", "").strip()
        usd_raw = (m.group(5) or "").strip().replace(",", "")
        usd = _parse_usd(usd_raw)
        ton = _parse_ton(ton_raw)
        if months in PREMIUM_MONTHS and usd > 0:
            options.append(
                {
                    "months": months,
                    "label": (m.group(2) or "").strip(),
                    "discount": (m.group(3) or "").strip() or None,
                    "usd": usd,
                    "ton": ton,
                }
            )
    return options


def get_premium_price_quote(months: int) -> dict[str, Decimal]:
    """USD + native (TON/GRAM) price for a Premium gift duration.

    Scrapes ``/premium/gift`` — Fragment's current gift form. The library's
    ``get_premium_prices()`` still hits ``/premium``, which is only a landing page.
    """
    months_n = validate_premium_months(months)

    from django.core.cache import cache

    cache_key = PREMIUM_PRICE_CACHE_KEY.format(months=months_n)
    last_good_key = PREMIUM_PRICE_LAST_GOOD_KEY.format(months=months_n)
    cached = _decode_price_cache(cache.get(cache_key))
    if cached is not None:
        return cached

    async def _fn(client):
        from FragmentAPI.types.constants import PREMIUM_GIFT_PAGE
        from FragmentAPI.utils.http import build_headers, fetch_page_ajax

        cookies = client._require_cookies()
        headers = build_headers(PREMIUM_GIFT_PAGE)
        data = await fetch_page_ajax(
            cookies,
            headers,
            PREMIUM_GIFT_PAGE,
            client.timeout,
        )
        html = (data or {}).get("h", "") if isinstance(data, dict) else ""
        options = _parse_premium_options_html(html or "")
        match = next((opt for opt in options if opt["months"] == months_n), None)
        if match is None:
            raise ClientError(
                "QUOTE_UNAVAILABLE",
                "Fragment returned no Premium price for this duration",
                503,
            )
        return {
            "usd": match["usd"].quantize(Decimal("0.000001")),
            "ton": match["ton"].quantize(Decimal("0.000001")),
        }

    try:
        quote = _run_with_client(_fn, require_cookies=True)
    except ClientError as exc:
        return _serve_stale_price_or_raise(last_good_key, exc)
    except Exception as exc:  # noqa: BLE001
        return _serve_stale_price_or_raise(last_good_key, exc)

    out = {"usd": Decimal(quote["usd"]), "ton": Decimal(quote["ton"])}
    _write_price_caches(
        live_key=cache_key,
        last_good_key=last_good_key,
        quote=out,
        live_ttl=PREMIUM_PRICE_CACHE_TTL,
        last_good_ttl=PREMIUM_PRICE_LAST_GOOD_TTL,
    )
    return out


def get_premium_usd_price(months: int) -> Decimal:
    return get_premium_price_quote(months)["usd"]


def validate_premium_recipient(username: str, *, months: int = 3) -> dict[str, Any]:
    """Resolve a Telegram Premium gift recipient via Fragment.

    Distinguishes «user not found» from «already subscribed to Premium».
    Does not start OAuth (fail-fast AUTH) so blur-validate stays snappy.
    """
    handle = normalize_username(username)
    months_n = validate_premium_months(months)
    queries = (f"@{handle}", handle)
    http_timeout = VALIDATE_HTTP_TIMEOUT_SEC

    async def _fn(client):
        from FragmentAPI.types.constants import PREMIUM_GIFT_PAGE
        from FragmentAPI.utils.http import build_headers, post_FragmentAPI

        headers = build_headers(PREMIUM_GIFT_PAGE)
        fragment_hash = await _fragment_hash_cached(
            client.cookies,
            headers,
            PREMIUM_GIFT_PAGE,
            http_timeout,
        )
        last_error = ""
        async with __import__("httpx").AsyncClient(
            cookies=client.cookies,
            timeout=http_timeout,
        ) as session:
            for query in queries:
                try:
                    result = await post_FragmentAPI(
                        session,
                        fragment_hash,
                        headers,
                        {
                            "method": "searchPremiumGiftRecipient",
                            "query": query,
                            "months": months_n,
                        },
                    )
                except Exception as exc:  # noqa: BLE001
                    last_error = str(exc)[:200]
                    logger.warning("premium_recipient_lookup_failed query=%s: %s", query, exc)
                    continue
                if not isinstance(result, dict):
                    continue
                err = str(result.get("error") or result.get("err") or "").strip()
                if err and _is_premium_already_subscribed_message(err):
                    return {"__already_subscribed__": True}
                if err:
                    last_error = err[:200]
                    # Fragment often returns an error blob without `found` for ineligible recipients.
                    if _is_premium_already_subscribed_message(err):
                        return {"__already_subscribed__": True}
                    continue
                found = result.get("found") or {}
                recipient = found.get("recipient") or ""
                if not recipient:
                    # Some responses put the human message at the top level without `error` key.
                    blob = str(result)[:300]
                    if _is_premium_already_subscribed_message(blob):
                        return {"__already_subscribed__": True}
                    continue
                photo = found.get("photo") or found.get("photo_url") or ""
                photo_url = _photo_url_from_fragment_html(str(photo)) if photo else None
                photo_url, photo_is_placeholder = _recipient_photo_fields(photo_url)
                return {
                    "username": handle,
                    "name": (found.get("name") or "").strip(),
                    "recipient": recipient,
                    "photo_url": photo_url,
                    "photo_is_placeholder": photo_is_placeholder,
                    "myself": bool(found.get("myself", False)),
                }
        if last_error:
            if _is_premium_already_subscribed_message(last_error):
                return {"__already_subscribed__": True}
            logger.info("premium_recipient_not_found @%s: %s", handle, last_error)
        return None

    try:
        found = _run_with_client(_fn, require_cookies=True, allow_auto_auth=False)
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _map_fragment_error(exc) from exc

    if isinstance(found, dict) and found.get("__already_subscribed__"):
        raise _premium_already_subscribed_error()
    if not found:
        raise ClientError("INVALID_RECIPIENT", "Telegram user not found", 400)
    return found


def _purchase_premium_once(
    *,
    fragment_username: str,
    handle: str,
    months: int,
    payment_method: str,
    show_sender: bool,
) -> dict[str, Any]:
    async def _fn(client):
        result = await client.purchase_premium(
            fragment_username,
            months,
            show_sender=bool(show_sender),
            payment_method=payment_method,
        )
        return {
            "transaction_id": getattr(result, "transaction_id", "") or "",
            "username": getattr(result, "username", handle) or handle,
            "amount": int(getattr(result, "amount", months) or months),
            "payment_method": getattr(result, "payment_method", payment_method) or payment_method,
            "raw_type": result.__class__.__name__,
        }

    from . import fragment_broadcast

    fragment_broadcast.install()
    try:
        return _run_with_client(_fn, require_cookies=True, allow_auto_auth=True)
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _map_fragment_error(exc) from exc


def purchase_premium(
    *,
    username: str,
    months: int,
    payment_method: str | None = None,
    need_usdt: Decimal | None = None,
) -> dict[str, Any]:
    """Gift Premium on Fragment, preferring USDT then falling back to native TON."""
    handle = normalize_username(username)
    months_n = validate_premium_months(months)
    fragment_username = f"@{handle}"

    if payment_method:
        methods = [payment_method]
    else:
        quote = get_premium_price_quote(months_n)
        methods = payment_methods_to_try(
            need_usdt=Decimal(need_usdt if need_usdt is not None else quote["usd"]),
            need_ton=quote["ton"],
        )

    show_sender = fragment_show_sender()
    last_exc: ClientError | None = None
    for method in methods:
        try:
            result = _purchase_premium_once(
                fragment_username=fragment_username,
                handle=handle,
                months=months_n,
                payment_method=method,
                show_sender=show_sender,
            )
            result["payment_method"] = method
            result["attempted_methods"] = list(methods)
            result["show_sender"] = show_sender
            return result
        except ClientError as exc:
            last_exc = exc
            if exc.code in _NO_FALLBACK_CODES or _fallback_unsafe():
                raise
            if method == methods[-1]:
                raise
            logger.warning(
                "purchase_premium method=%s failed (%s): %s — trying next %s",
                method,
                exc.code,
                exc.client_message,
                methods[methods.index(method) + 1 :],
            )

    assert last_exc is not None
    raise last_exc


def normalize_username(value: str) -> str:
    handle = (value or "").strip().lstrip("@")
    if not handle or len(handle) < 5 or len(handle) > 32:
        raise ClientError("INVALID_RECIPIENT", "Enter a valid Telegram username", 400)
    if not handle.replace("_", "").isalnum():
        raise ClientError("INVALID_RECIPIENT", "Enter a valid Telegram username", 400)
    if not handle[0].isalpha():
        raise ClientError("INVALID_RECIPIENT", "Enter a valid Telegram username", 400)
    return handle


def cookies_json_safe(cookies: dict[str, str] | None) -> str:
    return json.dumps(cookies or {}, separators=(",", ":"), sort_keys=True)
