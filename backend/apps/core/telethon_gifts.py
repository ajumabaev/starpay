"""Telethon helpers for unlimited star-gift catalog + send + Stars balance."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from django.core.cache import cache

from .exceptions import ClientError
from .models import Account
from .telethon_auth import build_telegram_client, exclusive_session_lock_yielding

logger = logging.getLogger(__name__)


def _gift_ops_account() -> Account | None:
    from .services import get_gift_ops_account

    return get_gift_ops_account()

STAR_GIFTS_HASH_CACHE_KEY = "telethon_star_gifts_hash"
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


def _client_for(account: Account):
    api_id = int(account.resolved_api_id() or 0)
    api_hash = (account.resolved_api_hash() or "").strip()
    session_path = account.resolved_session_path()
    if not api_id or not api_hash or not session_path:
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)
    return build_telegram_client(session_path, api_id, api_hash), session_path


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
        await client.connect()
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
                is_animated = bool(getattr(sticker, "mime_type", "") and "tgsticker" in str(getattr(sticker, "mime_type", "")).lower())
                # Also treat application/x-tgsticker
                mime = str(getattr(sticker, "mime_type", "") or "").lower()
                if "tgs" in mime or "tgsticker" in mime:
                    is_animated = True
                media: dict[str, Any] = {}
                file_unique = ""
                if sticker is not None:
                    try:
                        content, ext, file_unique = await _download_sticker_bytes(client, sticker)
                        media["sticker"] = {"content": content, "ext": ext, "file_unique_id": file_unique}
                        # Thumb if present on document
                        thumbs = getattr(sticker, "thumbs", None) or []
                        if thumbs:
                            try:
                                thumb_bytes = await client.download_media(sticker, thumb=-1, file=bytes)
                                if thumb_bytes:
                                    media["thumb"] = {
                                        "content": bytes(thumb_bytes),
                                        "ext": "webp",
                                        "file_unique_id": f"{file_unique}:thumb",
                                    }
                            except Exception:  # noqa: BLE001
                                logger.debug("gift_thumb_download_failed", exc_info=True)
                        await asyncio.sleep(MEDIA_DOWNLOAD_DELAY_SECONDS)
                    except Exception:  # noqa: BLE001
                        logger.warning("gift_sticker_download_failed id=%s", getattr(gift, "id", None), exc_info=True)
                rows.append(
                    {
                        "gift_id": str(gift.id),
                        "star_count": int(getattr(gift, "stars", 0) or 0),
                        "is_animated": is_animated,
                        "file_unique_id": file_unique,
                        "media": media,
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
        await client.connect()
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
    with exclusive_session_lock_yielding(session_path, timeout=60):
        await client.connect()
        try:
            entity = await client.get_entity(handle)
            return {
                "username": getattr(entity, "username", None) or handle,
                "telegram_id": int(getattr(entity, "id", 0) or 0),
                "name": (
                    f"{getattr(entity, 'first_name', '') or ''} {getattr(entity, 'last_name', '') or ''}"
                ).strip(),
            }
        finally:
            await client.disconnect()


def resolve_gift_recipient(username: str, account: Account | None = None) -> dict[str, Any]:
    acc = account or _gift_ops_account()
    if not acc:
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)
    try:
        info = _run(_resolve_username_async(acc, username))
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.info("gift_recipient_resolve_failed @%s: %s", username, exc)
        raise ClientError("INVALID_RECIPIENT", "Telegram user not found", 400) from exc
    if not info or not info.get("telegram_id"):
        raise ClientError("INVALID_RECIPIENT", "Telegram user not found", 400)
    return info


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
        await client.connect()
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
            form = await client(GetPaymentFormRequest(invoice=invoice))
            await client(SendStarsFormRequest(form_id=form.form_id, invoice=invoice))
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
        await client.connect()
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
