"""Telethon helpers for unlimited star-gift catalog + send + Stars balance."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from django.core.cache import cache

from .exceptions import ClientError
from .models import Account
from .telethon_auth import build_telegram_client, connect_with_proxy_fallback, exclusive_session_lock_yielding

logger = logging.getLogger(__name__)


def _gift_ops_account() -> Account | None:
    from .services import get_gift_ops_account

    return get_gift_ops_account()

STAR_GIFTS_HASH_CACHE_KEY = "telethon_star_gifts_hash"
# Entry warm — align with Fragment ``RECIPIENT_CACHE_TTL`` (blur validate).
GIFT_RECIPIENT_RESOLVE_CACHE_KEY = "telethon:gift_recipient_resolve:v1:{handle}"
GIFT_RECIPIENT_RESOLVE_CACHE_TTL = 90
GIFT_PRIVACY_OK_CACHE_KEY = "telethon:gift_privacy_ok:v1:{tid}:{kind}:{gid}"
GIFT_PRIVACY_OK_CACHE_TTL = 90
_GIFT_VALIDATE_WARM_PREFIX = "core:gift_validate_warm:v1:"


def _gift_recipient_resolve_cache_key(handle: str) -> str:
    return GIFT_RECIPIENT_RESOLVE_CACHE_KEY.format(
        handle=(handle or "").strip().lstrip("@").lower(),
    )


def _gift_privacy_ok_cache_key(
    telegram_id: int,
    gift_id: str | None,
    gift_kind: str,
) -> str:
    kind = (gift_kind or "unlimited").strip().lower()
    gid = int(gift_id or 0)
    return GIFT_PRIVACY_OK_CACHE_KEY.format(tid=int(telegram_id or 0), kind=kind, gid=gid)


def _gift_validate_warm_dedupe_key(
    user_id: int,
    gift_id: str | None,
    gift_kind: str,
) -> str:
    kind = (gift_kind or "unlimited").strip().lower()
    gid = int(gift_id or 0)
    return f"{_GIFT_VALIDATE_WARM_PREFIX}{int(user_id)}:{kind}:{gid}"


MIN_FRAGMENT_STAR_PURCHASE = 50
MAX_FRAGMENT_TOPUP_ATTEMPTS = 5
STAR_BALANCE_POLL_ATTEMPTS = 8
STAR_BALANCE_POLL_SECONDS = 2.0
MEDIA_DOWNLOAD_DELAY_SECONDS = 0.35


def fragment_purchase_amount(shortfall: int) -> int:
    return max(MIN_FRAGMENT_STAR_PURCHASE, int(shortfall))


def _run(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    result: dict[str, Any] = {}
    error: list[BaseException] = []

    def _target() -> None:
        try:
            result["value"] = asyncio.run(coro)
        except BaseException as exc:  # noqa: BLE001
            error.append(exc)

    import threading

    thread = threading.Thread(target=_target, daemon=True)
    thread.start()
    thread.join()
    if error:
        raise error[0]
    return result.get("value")


def _client_for(account: Account, *, purpose: str = "gift_ops", use_proxy: bool = True):
    api_id = int(account.resolved_api_id() or 0)
    api_hash = (account.resolved_api_hash() or "").strip()
    session_path = account.resolved_session_path()
    if not api_id or not api_hash or not session_path:
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)
    return (
        build_telegram_client(
            session_path,
            api_id,
            api_hash,
            account_id=int(account.pk),
            account=account,
            purpose=purpose,
            use_proxy=use_proxy,
        ),
        session_path,
    )


async def _ensure_connected(client, account: Account, *, purpose: str = "gift_ops"):
    """Connect; fall back to direct if sticky proxy is dead. Call inside session lock."""

    def _rebuild_direct():
        direct, _ = _client_for(account, purpose=purpose, use_proxy=False)
        return direct

    return await connect_with_proxy_fallback(client, rebuild_without_proxy=_rebuild_direct)


def _is_catalog_gift(gift) -> bool:
    """Ordinary sendable gifts — skip sold-out / auction / upgrade-only collectibles."""
    from telethon.tl.types import StarGift

    if not isinstance(gift, StarGift):
        return False
    if getattr(gift, "sold_out", False):
        return False
    if getattr(gift, "upgrade_stars", None):
        return False
    if getattr(gift, "auction", False):
        return False
    remains = getattr(gift, "availability_remains", None)
    if remains is not None and int(remains) <= 0:
        return False
    per_user = getattr(gift, "per_user_remains", None)
    if per_user is not None and int(per_user) <= 0:
        return False
    # Limited editions are out of scope for v1.
    if getattr(gift, "limited", False) or getattr(gift, "availability_total", None) is not None:
        return False
    return True


async def _download_sticker_bytes(client, document) -> tuple[bytes, str, str]:
    """Return (content, extension, file_unique_id)."""
    unique = str(getattr(document, "id", "") or "")
    mime = (getattr(document, "mime_type", None) or "").lower()
    ext = "tgs" if "tgs" in mime or mime.endswith("gzip") else "webp"
    if mime.startswith("video/"):
        ext = "webm"
    # Prefer thumb for static preview when available later.
    data = await client.download_media(document, file=bytes)
    if not data:
        raise RuntimeError("empty sticker download")
    attrs = getattr(document, "attributes", None) or []
    for attr in attrs:
        uid = getattr(attr, "file_unique_id", None) or getattr(attr, "file_name", None)
        if uid:
            unique = str(uid)
            break
    file_unique = str(getattr(document, "file_unique_id", None) or unique)
    return bytes(data), ext, file_unique


async def _fetch_catalog_rows_async(account: Account) -> list[dict[str, Any]]:
    from telethon.tl.functions.payments import GetStarGiftsRequest

    client, session_path = _client_for(account)
    rows: list[dict[str, Any]] = []
    with exclusive_session_lock_yielding(session_path, timeout=120):
        client = await _ensure_connected(client, account)
        try:
            if not await client.is_user_authorized():
                raise ClientError("GIFT_ACCOUNT_UNAUTHORIZED", "Gift Telethon account is not authorized", 503)
            cached_hash = int(cache.get(STAR_GIFTS_HASH_CACHE_KEY) or 0)
            result = await client(GetStarGiftsRequest(hash=cached_hash))
            # StarGiftsNotModified → keep previous; return empty sentinel via None from caller
            if result.__class__.__name__ == "StarGiftsNotModified":
                return []
            gifts = list(getattr(result, "gifts", None) or [])
            cache.set(STAR_GIFTS_HASH_CACHE_KEY, int(getattr(result, "hash", 0) or 0), timeout=None)
            for gift in gifts:
                if not _is_catalog_gift(gift):
                    continue
                sticker = getattr(gift, "sticker", None)
                mime = str(getattr(sticker, "mime_type", "") or "").lower()
                is_animated = "tgs" in mime or "tgsticker" in mime
                file_unique = ""
                sticker_ref: dict[str, Any] = {}
                if sticker is not None:
                    file_unique = str(getattr(sticker, "file_unique_id", None) or getattr(sticker, "id", "") or "")
                    ref_bytes = getattr(sticker, "file_reference", None) or b""
                    import base64

                    sticker_ref = {
                        "id": int(getattr(sticker, "id", 0) or 0),
                        "access_hash": int(getattr(sticker, "access_hash", 0) or 0),
                        "file_reference": base64.b64encode(bytes(ref_bytes)).decode("ascii"),
                        "dc_id": int(getattr(sticker, "dc_id", 0) or 0),
                        "mime_type": str(getattr(sticker, "mime_type", "") or ""),
                        "size": int(getattr(sticker, "size", 0) or 0),
                    }
                rows.append(
                    {
                        "gift_id": str(gift.id),
                        "star_count": int(getattr(gift, "stars", 0) or 0),
                        "is_animated": is_animated,
                        "file_unique_id": file_unique,
                        "sticker_ref": sticker_ref,
                        "media": {},
                    }
                )
        finally:
            await client.disconnect()
    return rows


def fetch_catalog_rows(account: Account | None = None) -> list[dict[str, Any]] | None:
    acc = account or _gift_ops_account()
    if not acc:
        logger.warning("gift_catalog_sync skipped — no gift_ops account")
        return None
    try:
        return _run(_fetch_catalog_rows_async(acc))
    except ClientError:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("gift_catalog_fetch_failed")
        raise ClientError("GIFT_SYNC_FAILED", "Failed to sync Telegram gifts", 502)


async def _star_balance_async(account: Account) -> int:
    from telethon.tl.functions.payments import GetStarsStatusRequest
    from telethon.tl.types import InputPeerSelf

    client, session_path = _client_for(account)
    with exclusive_session_lock_yielding(session_path, timeout=60):
        client = await _ensure_connected(client, account)
        try:
            status = await client(GetStarsStatusRequest(peer=InputPeerSelf()))
            balance = getattr(status, "balance", None)
            return int(getattr(balance, "amount", 0) or 0)
        finally:
            await client.disconnect()


def get_telethon_star_balance(account: Account | None = None) -> int:
    acc = account or _gift_ops_account()
    if not acc:
        return 0
    return int(_run(_star_balance_async(acc)) or 0)


def wait_for_star_balance(account: Account, *, minimum: int) -> int:
    last = 0
    for _ in range(STAR_BALANCE_POLL_ATTEMPTS):
        last = get_telethon_star_balance(account)
        if last >= minimum:
            return last
        time.sleep(STAR_BALANCE_POLL_SECONDS)
    return last


async def _resolve_username_async(account: Account, username: str) -> dict[str, Any]:
    handle = (username or "").strip().lstrip("@")
    client, session_path = _client_for(account)
    try:
        with exclusive_session_lock_yielding(session_path, timeout=12):
            client = await _ensure_connected(client, account)
            try:
                entity = await client.get_entity(handle)
                telegram_id = int(getattr(entity, "id", 0) or 0)
                return {
                    "username": getattr(entity, "username", None) or handle,
                    "telegram_id": telegram_id,
                    "name": (
                        f"{getattr(entity, 'first_name', '') or ''} {getattr(entity, 'last_name', '') or ''}"
                    ).strip(),
                    # Lazy same-origin proxy — bytes fetched on GET, not during validate.
                    "photo_url": f"/api/recipients/photo/{telegram_id}" if telegram_id else None,
                }
            finally:
                await client.disconnect()
    except TimeoutError as exc:
        raise ClientError(
            "GIFT_ACCOUNT_BUSY",
            "Recipient lookup is busy — try again in a moment",
            503,
        ) from exc


def _disallowed_blocks_unlimited(disallowed: Any) -> bool:
    return bool(getattr(disallowed, "disallow_unlimited_stargifts", False))


def _disallowed_blocks_unique(disallowed: Any) -> bool:
    return bool(getattr(disallowed, "disallow_unique_stargifts", False))


def _disallowed_blocks_limited(disallowed: Any) -> bool:
    return bool(getattr(disallowed, "disallow_limited_stargifts", False))


async def _assert_recipient_accepts_gifts_async(
    account: Account,
    *,
    telegram_id: int,
    gift_id: str | None = None,
    gift_kind: str = "unlimited",
) -> None:
    """Raise if the peer's privacy settings block receiving this gift type.

    Uses userFull.disallowed_gifts (no Stars spend). Optionally calls
    payments.checkCanSendGift for gift-level locks (still no send).
    """
    from telethon.tl.functions.payments import CheckCanSendGiftRequest
    from telethon.tl.functions.users import GetFullUserRequest

    client, session_path = _client_for(account)
    with exclusive_session_lock_yielding(session_path, timeout=20):
        client = await _ensure_connected(client, account)
        try:
            entity = await client.get_entity(int(telegram_id))
            full = await client(GetFullUserRequest(entity))
            full_user = getattr(full, "full_user", None) or full
            disallowed = getattr(full_user, "disallowed_gifts", None)
            kind = (gift_kind or "unlimited").strip().lower()
            blocked = False
            if disallowed is not None:
                if kind in {"unique", "collectible", "nft"}:
                    blocked = _disallowed_blocks_unique(disallowed)
                elif kind == "limited":
                    blocked = _disallowed_blocks_limited(disallowed)
                else:
                    blocked = _disallowed_blocks_unlimited(disallowed)
            if blocked:
                raise ClientError(
                    "GIFT_RECIPIENT_DISALLOWED",
                    "This user does not accept Telegram gifts",
                    400,
                )

            gid = int(gift_id or 0)
            if gid > 0:
                try:
                    result = await client(CheckCanSendGiftRequest(gift_id=gid))
                except Exception as exc:  # noqa: BLE001
                    # Older layers / unknown gift — privacy check above is enough.
                    logger.info("check_can_send_gift_skipped gift=%s err=%s", gid, exc)
                    return
                name = type(result).__name__
                if "Fail" in name:
                    reason = getattr(result, "reason", None)
                    text = (getattr(reason, "text", None) or str(reason or "") or "").strip()
                    raise ClientError(
                        "GIFT_RECIPIENT_DISALLOWED",
                        text[:200] or "This gift cannot be sent to this user",
                        400,
                    )
        finally:
            await client.disconnect()


def assert_recipient_accepts_gifts(
    *,
    telegram_id: int,
    gift_id: str | None = None,
    gift_kind: str = "unlimited",
    account: Account | None = None,
) -> None:
    acc = account or _gift_ops_account()
    if not acc:
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)
    tid = int(telegram_id or 0)
    if tid <= 0:
        raise ClientError("INVALID_RECIPIENT", "Telegram user not found", 400)
    privacy_key = _gift_privacy_ok_cache_key(tid, gift_id, gift_kind)
    if cache.get(privacy_key):
        return
    try:
        _run(
            _assert_recipient_accepts_gifts_async(
                acc,
                telegram_id=tid,
                gift_id=gift_id,
                gift_kind=gift_kind,
            )
        )
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.info("gift_recipient_privacy_check_failed id=%s: %s", telegram_id, exc)
        # Do not soft-pass privacy failures — surface as temporary so FE can retry.
        raise ClientError(
            "GIFT_ACCOUNT_BUSY",
            "Could not verify gift privacy — try again in a moment",
            503,
        ) from exc
    try:
        cache.set(privacy_key, 1, timeout=GIFT_PRIVACY_OK_CACHE_TTL)
    except Exception:  # noqa: BLE001
        pass


def resolve_gift_recipient(
    username: str,
    account: Account | None = None,
    *,
    gift_id: str | None = None,
    gift_kind: str = "unlimited",
    check_privacy: bool = True,
) -> dict[str, Any]:
    acc = account or _gift_ops_account()
    if not acc:
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)
    handle = (username or "").strip().lstrip("@")
    info: dict[str, Any] | None = None
    cached = cache.get(_gift_recipient_resolve_cache_key(handle))
    if isinstance(cached, dict) and cached.get("telegram_id"):
        info = dict(cached)
    if info is None:
        try:
            info = _run(_resolve_username_async(acc, username))
        except ClientError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.info("gift_recipient_resolve_failed @%s: %s", username, exc)
            raise ClientError("INVALID_RECIPIENT", "Telegram user not found", 400) from exc
        if info and info.get("telegram_id"):
            try:
                cache.set(
                    _gift_recipient_resolve_cache_key(handle),
                    info,
                    timeout=GIFT_RECIPIENT_RESOLVE_CACHE_TTL,
                )
            except Exception:  # noqa: BLE001
                pass
    if not info or not info.get("telegram_id"):
        raise ClientError("INVALID_RECIPIENT", "Telegram user not found", 400)
    if check_privacy:
        assert_recipient_accepts_gifts(
            telegram_id=int(info["telegram_id"]),
            gift_id=gift_id,
            gift_kind=gift_kind,
            account=acc,
        )
    return info


def run_warm_self_gift_recipient_validate(
    user_id: int,
    *,
    gift_id: str | None,
    gift_kind: str = "unlimited",
) -> dict[str, Any]:
    """Background: full GIFTS validate for the viewer's @ (entity + privacy caches)."""
    from .models import User

    user = User.objects.filter(pk=int(user_id)).only("id", "telegram_username").first()
    handle = (getattr(user, "telegram_username", None) or "").strip().lstrip("@")
    if not user or not handle:
        return {"ok": True, "skipped": True, "reason": "no_username"}
    gid = (gift_id or "").strip() or None
    kind = (gift_kind or "unlimited").strip().lower()
    dedupe = _gift_validate_warm_dedupe_key(int(user.id), gid, kind)
    if not cache.add(dedupe, 1, timeout=GIFT_RECIPIENT_RESOLVE_CACHE_TTL):
        return {"ok": True, "skipped": True, "reason": "deduped"}
    try:
        resolve_gift_recipient(handle, gift_id=gid, gift_kind=kind, check_privacy=True)
    except ClientError as exc:
        return {
            "ok": True,
            "warmed": False,
            "code": getattr(exc, "code", "") or "",
        }
    except Exception as exc:  # noqa: BLE001
        logger.debug("warm_self_gift_validate_failed user=%s: %s", user.id, exc, exc_info=True)
        return {"ok": False, "error": str(exc)[:200]}
    return {"ok": True, "warmed": True}


RECIPIENT_PHOTO_CACHE_TTL = 6 * 3600
RECIPIENT_PHOTO_NEGATIVE_TTL = 3600
APP_USER_PROFILE_PHOTO_CACHE_PREFIX = "core:app_user_profile_photo:v1:"
APP_USER_PROFILE_PHOTO_CACHE_TTL = 6 * 3600
APP_USER_PROFILE_PHOTO_NEGATIVE_TTL = 180


def _gift_resolve_info_from_entity(entity: Any, handle: str) -> dict[str, Any]:
    telegram_id = int(getattr(entity, "id", 0) or 0)
    return {
        "username": getattr(entity, "username", None) or handle,
        "telegram_id": telegram_id,
        "name": (
            f"{getattr(entity, 'first_name', '') or ''} {getattr(entity, 'last_name', '') or ''}"
        ).strip(),
        "photo_url": f"/api/recipients/photo/{telegram_id}" if telegram_id else None,
    }


async def _entry_self_telethon_warm_async(
    account: Account,
    telegram_id: int,
    *,
    username: str | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """One connect: gift @resolve cache + profile photo fingerprint (entry warm)."""
    client, session_path = _client_for(account)
    with exclusive_session_lock_yielding(session_path, timeout=60):
        client = await _ensure_connected(client, account)
        try:
            entity = None
            handle = (username or "").strip().lstrip("@")
            if handle:
                try:
                    entity = await client.get_entity(handle)
                except Exception:  # noqa: BLE001
                    entity = None
            if entity is None:
                tid = int(telegram_id or 0)
                if tid > 0:
                    entity = await client.get_entity(tid)
            if entity is None:
                return None, None
            info = _gift_resolve_info_from_entity(entity, handle or str(getattr(entity, "id", "")))
            photos = await client.get_profile_photos(entity, limit=1)
            if not photos:
                fingerprint = "mt:none"
            else:
                photo = photos[0]
                photo_id = int(getattr(photo, "id", 0) or 0)
                when = getattr(photo, "date", None)
                ts = int(when.timestamp()) if when is not None else 0
                fingerprint = f"mt:{photo_id}:{ts}"[:128]
            return info, fingerprint
        finally:
            await client.disconnect()


def entry_self_telethon_warm(
    telegram_id: int,
    account: Account | None = None,
    *,
    username: str | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    tid = int(telegram_id or 0)
    handle = (username or "").strip().lstrip("@")
    if tid <= 0 and not handle:
        return None, None
    acc = account or _gift_ops_account()
    if not acc:
        return None, None
    try:
        return _run(_entry_self_telethon_warm_async(acc, tid, username=username))
    except TimeoutError as exc:
        raise ClientError(
            "GIFT_ACCOUNT_BUSY",
            "Profile photo check is busy — try again later",
            503,
        ) from exc
    except Exception as exc:  # noqa: BLE001
        logger.info(
            "entry_self_telethon_warm_failed id=%s handle=%s: %s",
            tid,
            handle or "-",
            exc,
        )
        return None, None


def warm_gift_recipient_resolve_for_username(username: str | None) -> dict[str, Any] | None:
    """Background: prime GIFTS blur ``get_entity`` cache for the viewer's @ (no privacy yet)."""
    handle = (username or "").strip().lstrip("@")
    if not handle:
        return None
    cache_key = _gift_recipient_resolve_cache_key(handle)
    cached = cache.get(cache_key)
    if isinstance(cached, dict) and cached.get("telegram_id"):
        return cached
    info, _fp = entry_self_telethon_warm(0, username=handle)
    if isinstance(info, dict) and info.get("telegram_id"):
        try:
            cache.set(cache_key, info, timeout=GIFT_RECIPIENT_RESOLVE_CACHE_TTL)
        except Exception:  # noqa: BLE001
            pass
        return info
    return None


async def _profile_photo_fingerprint_async(
    account: Account,
    telegram_id: int,
    *,
    username: str | None = None,
) -> str | None:
    """Stable ``mt:{photo_id}:{date}`` fingerprint for the current profile photo."""
    _info, fingerprint = await _entry_self_telethon_warm_async(
        account,
        telegram_id,
        username=username,
    )
    return fingerprint


def app_user_profile_photo_fingerprint(
    telegram_id: int,
    account: Account | None = None,
    *,
    username: str | None = None,
) -> str | None:
    """MTProto photo version for background R2 reconcile (gift Telethon session)."""
    tid = int(telegram_id or 0)
    handle = (username or "").strip().lstrip("@").lower()
    if tid <= 0 and not handle:
        return None
    acc = account or _gift_ops_account()
    if not acc:
        return None
    try:
        return _run(_profile_photo_fingerprint_async(acc, tid, username=username))
    except TimeoutError as exc:
        raise ClientError(
            "GIFT_ACCOUNT_BUSY",
            "Profile photo check is busy — try again later",
            503,
        ) from exc
    except Exception as exc:  # noqa: BLE001
        logger.info(
            "app_user_profile_photo_fingerprint_failed id=%s handle=%s: %s",
            tid,
            handle or "-",
            exc,
        )
        return None


async def _download_profile_photo_async(
    account: Account,
    telegram_id: int,
    *,
    username: str | None = None,
) -> bytes | None:
    client, session_path = _client_for(account)
    with exclusive_session_lock_yielding(session_path, timeout=60):
        client = await _ensure_connected(client, account)
        try:
            entity = None
            handle = (username or "").strip().lstrip("@")
            if handle:
                try:
                    entity = await client.get_entity(handle)
                except Exception:  # noqa: BLE001
                    entity = None
            if entity is None:
                tid = int(telegram_id or 0)
                if tid > 0:
                    entity = await client.get_entity(tid)
            if entity is None:
                return None
            data = await client.download_profile_photo(entity, file=bytes)
            if isinstance(data, (bytes, bytearray)) and data:
                return bytes(data)
            return None
        finally:
            await client.disconnect()


def _app_user_profile_photo_cache_key(telegram_id: int, username: str | None) -> str:
    tid = int(telegram_id or 0)
    handle = (username or "").strip().lstrip("@").lower()
    if tid > 0 and handle:
        return f"{APP_USER_PROFILE_PHOTO_CACHE_PREFIX}{tid}:{handle}"
    if tid > 0:
        return f"{APP_USER_PROFILE_PHOTO_CACHE_PREFIX}{tid}"
    return f"{APP_USER_PROFILE_PHOTO_CACHE_PREFIX}{handle}"


def clear_app_user_profile_photo_cache(
    *,
    telegram_id: int | None = None,
    username: str | None = None,
) -> None:
    from django.core.cache import cache

    key = _app_user_profile_photo_cache_key(int(telegram_id or 0), username)
    try:
        cache.delete(key)
    except Exception:  # noqa: BLE001
        pass


def app_user_profile_photo_bytes(
    telegram_id: int,
    account: Account | None = None,
    *,
    username: str | None = None,
) -> tuple[bytes, str] | None:
    """App-user avatars — separate Redis keys from ``/api/recipients/photo``."""
    from django.core.cache import cache

    tid = int(telegram_id or 0)
    handle = (username or "").strip().lstrip("@").lower()
    if tid <= 0 and not handle:
        return None
    cache_key = _app_user_profile_photo_cache_key(tid, username)
    cached = cache.get(cache_key)
    if cached == "__missing__":
        return None
    if isinstance(cached, (bytes, bytearray)) and cached:
        return bytes(cached), "image/webp"

    acc = account or _gift_ops_account()
    if not acc:
        return None
    try:
        data = _run(_download_profile_photo_async(acc, tid, username=username))
    except Exception as exc:  # noqa: BLE001
        logger.info(
            "app_user_profile_photo_failed id=%s handle=%s: %s",
            tid,
            handle or "-",
            exc,
        )
        cache.set(cache_key, "__missing__", timeout=APP_USER_PROFILE_PHOTO_NEGATIVE_TTL)
        return None
    if not data:
        cache.set(cache_key, "__missing__", timeout=APP_USER_PROFILE_PHOTO_NEGATIVE_TTL)
        return None
    from .avatar_media import raster_avatar_webp_variants

    encoded = raster_avatar_webp_variants(data)
    if encoded:
        data = encoded[0]
        content_type = "image/webp"
    else:
        content_type = "image/jpeg"
    cache.set(cache_key, data, timeout=APP_USER_PROFILE_PHOTO_CACHE_TTL)
    return data, content_type


def recipient_profile_photo_bytes(
    telegram_id: int,
    account: Account | None = None,
    *,
    username: str | None = None,
) -> tuple[bytes, str] | None:
    """Return (bytes, content_type) for a Telegram user avatar, cached in Redis."""
    from django.core.cache import cache

    tid = int(telegram_id or 0)
    handle = (username or "").strip().lstrip("@").lower()
    if tid <= 0 and not handle:
        return None
    cache_key = f"recipient_photo_v2:{tid or handle}"
    cached = cache.get(cache_key)
    if cached == "__missing__":
        if handle and tid > 0:
            cached = None
        else:
            return None
    if isinstance(cached, (bytes, bytearray)) and cached:
        return bytes(cached), "image/webp"

    acc = account or _gift_ops_account()
    if not acc:
        return None
    try:
        data = _run(_download_profile_photo_async(acc, tid, username=username))
    except Exception as exc:  # noqa: BLE001
        logger.info("recipient_photo_failed id=%s handle=%s: %s", tid, handle or "-", exc)
        cache.set(cache_key, "__missing__", timeout=RECIPIENT_PHOTO_NEGATIVE_TTL)
        return None
    if not data:
        cache.set(cache_key, "__missing__", timeout=RECIPIENT_PHOTO_NEGATIVE_TTL)
        return None
    from .avatar_media import raster_avatar_webp_variants

    encoded = raster_avatar_webp_variants(data)
    if encoded:
        data = encoded[0]
        content_type = "image/webp"
    else:
        content_type = "image/jpeg"
    cache.set(cache_key, data, timeout=RECIPIENT_PHOTO_CACHE_TTL)
    return data, content_type


async def _send_gift_async(
    account: Account,
    *,
    recipient_telegram_id: int,
    gift_id: str,
    hide_name: bool,
    message: str | None,
) -> None:
    from telethon.tl.functions.payments import GetPaymentFormRequest, SendStarsFormRequest
    from telethon.tl.types import InputInvoiceStarGift, InputPeerUser, TextWithEntities

    client, session_path = _client_for(account)
    with exclusive_session_lock_yielding(session_path, timeout=90):
        client = await _ensure_connected(client, account)
        try:
            entity = await client.get_entity(int(recipient_telegram_id))
            peer = InputPeerUser(user_id=entity.id, access_hash=getattr(entity, "access_hash", 0) or 0)
            invoice_kwargs: dict[str, Any] = {
                "peer": peer,
                "gift_id": int(gift_id),
                "hide_name": bool(hide_name),
            }
            text = (message or "").strip()
            if text:
                invoice_kwargs["message"] = TextWithEntities(text=text[:200], entities=[])
            invoice = InputInvoiceStarGift(**invoice_kwargs)
            try:
                form = await client(GetPaymentFormRequest(invoice=invoice))
            except Exception as exc:  # noqa: BLE001
                msg = str(exc)[:200]
                low = msg.lower()
                if any(
                    bit in low
                    for bit in (
                        "privacy",
                        "disallow",
                        "forbidden",
                        "user_privacy",
                        "stargift_peer",
                        "peer_id_invalid",
                    )
                ):
                    raise ClientError(
                        "GIFT_RECIPIENT_DISALLOWED",
                        msg or "This user does not accept Telegram gifts",
                        400,
                    ) from exc
                raise ClientError(
                    "GIFT_SEND_FAILED",
                    msg or "Failed to prepare gift payment",
                    502,
                ) from exc
            try:
                await client(SendStarsFormRequest(form_id=form.form_id, invoice=invoice))
            except Exception as exc:  # noqa: BLE001
                # Form succeeded but send failed — still treat as not delivered for refund.
                raise ClientError(
                    "GIFT_SEND_FAILED",
                    str(exc)[:200] or "Failed to send gift",
                    502,
                ) from exc
        finally:
            await client.disconnect()


def send_telegram_gift_via_telethon(
    account: Account,
    *,
    recipient_telegram_id: int,
    gift_id: str,
    hide_name: bool = False,
    message: str | None = None,
) -> None:
    try:
        _run(
            _send_gift_async(
                account,
                recipient_telegram_id=recipient_telegram_id,
                gift_id=gift_id,
                hide_name=hide_name,
                message=message,
            )
        )
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("send_telegram_gift_failed gift=%s", gift_id)
        raise ClientError("GIFT_SEND_FAILED", str(exc)[:200] or "Failed to send gift", 502) from exc


async def _refresh_me_async(account: Account) -> dict[str, Any]:
    client, session_path = _client_for(account)
    with exclusive_session_lock_yielding(session_path, timeout=60):
        client = await _ensure_connected(client, account)
        try:
            me = await client.get_me()
            return {
                "telegram_user_id": int(getattr(me, "id", 0) or 0) or None,
                "telegram_username": (getattr(me, "username", None) or "").strip(),
            }
        finally:
            await client.disconnect()


def refresh_account_identity(account: Account) -> Account:
    info = _run(_refresh_me_async(account)) or {}
    fields = []
    uid = info.get("telegram_user_id")
    uname = (info.get("telegram_username") or "").strip()
    if uid and account.telegram_user_id != uid:
        account.telegram_user_id = uid
        fields.append("telegram_user_id")
    if uname and account.telegram_username != uname:
        account.telegram_username = uname
        fields.append("telegram_username")
    if fields:
        fields.append("updated_at")
        account.save(update_fields=fields)
    return account
