"""On-demand Telegram gift sticker proxy (MTProto → HTTP, Redis byte cache).

Heavy bytes (TGS / WebM / thumbs / previews) are downloaded via the gift-ops
Telethon account. That role stays **off** DataImpulse by default
(``TELETHON_PROXY_ROLES=nft_parse``) so animations do not burn residential GB.
"""

from __future__ import annotations

import base64
import logging
import time
from typing import Any

from django.core.cache import cache

from .exceptions import ClientError
from .models import TelegramGift
from .telethon_gifts import _client_for, _ensure_connected, _gift_ops_account, _run

logger = logging.getLogger(__name__)

# Browser + Redis: stickers rarely change; prefer longer TTL to spare Telethon.
MEDIA_CACHE_TTL = 86400  # 24 hours
MEDIA_NEGATIVE_CACHE_TTL = 120  # busy / transient miss — stop stampede
STICKER_MAP_CACHE_KEY = "gift_star_gifts_sticker_map_v1"
STICKER_MAP_TTL = 300
STICKER_MAP_LOCK_KEY = "gift_star_gifts_sticker_map_lock_v1"
STICKER_MAP_LOCK_TTL = 40
MEDIA_LOCK_TTL = 30


def _media_negative_key(kind: str, gift_id: str) -> str:
    return f"gift_media_neg_v1:{kind}:{gift_id}"

# Process-local Document objects (have thumbs) — Redis only stores InputDocument refs.
_DOCUMENT_BY_GIFT_ID: dict[str, Any] = {}


def gift_proxy_preview_path(gift_id: str) -> str:
    return f"/api/gifts/{gift_id}/preview"


def gift_proxy_thumb_path(gift_id: str) -> str:
    return f"/api/gifts/{gift_id}/thumb"


def gift_proxy_animated_path(gift_id: str) -> str:
    return f"/api/gifts/{gift_id}/animated"


def _revision_asset_public_url(asset) -> str:
    from .models import MediaAsset

    if not asset or not isinstance(asset, MediaAsset):
        return ""
    name = (getattr(getattr(asset, "file", None), "name", None) or "").strip()
    url = (asset.url or "").strip()
    if url.startswith("https://") and "/api/gifts/" not in url:
        return url
    if not name:
        return ""
    if url and not url.startswith("/api/"):
        return url
    try:
        from django.core.files.storage import default_storage

        if not default_storage.exists(name):
            return ""
    except Exception:  # noqa: BLE001
        return ""
    url = (asset.url or "").strip()
    if not url or url.startswith("/api/"):
        return ""
    return url


def _pick_public_media_url(*candidates: str | None) -> str:
    cdn: list[str] = []
    proxy: list[str] = []
    for raw in candidates:
        u = (raw or "").strip()
        if not u:
            continue
        if u.startswith("https://") and "/api/gifts/" not in u:
            cdn.append(u)
        else:
            proxy.append(u)
    if cdn:
        return cdn[0]
    return proxy[0] if proxy else ""


def resolve_gift_snapshot_media_urls(
    *,
    telegram_gift_id: str = "",
    media_revision_id: str | None = None,
    preview_url: str = "",
    thumb_url: str = "",
    animated_url: str = "",
) -> dict[str, str]:
    """Resolve order/quote gift media — prefer CDN over frozen /api proxy paths."""
    from .models import GiftMediaRevision, TelegramGift

    live_preview = live_thumb = live_animated = ""
    gid = (telegram_gift_id or "").strip()
    if gid:
        row = (
            TelegramGift.objects.select_related(
                "media_revision",
                "media_revision__preview",
                "media_revision__thumb",
                "media_revision__animated",
            )
            .filter(gift_id=gid)
            .first()
        )
        if row:
            media = gift_public_media_urls(row)
            live_preview = media.get("preview_url") or ""
            live_thumb = media.get("thumb_url") or ""
            live_animated = media.get("animated_url") or ""

    rev_id = (media_revision_id or "").strip()
    if rev_id and not _pick_public_media_url(live_preview, live_thumb):
        rev = (
            GiftMediaRevision.objects.select_related("preview", "thumb", "animated")
            .filter(pk=rev_id)
            .first()
        )
        if rev:
            if rev.preview:
                live_preview = live_preview or (rev.preview.url or "")
            if rev.thumb:
                live_thumb = live_thumb or (rev.thumb.url or "")
            if rev.animated:
                live_animated = live_animated or (rev.animated.url or "")

    preview = _pick_public_media_url(live_preview, preview_url)
    thumb = _pick_public_media_url(live_thumb, thumb_url, live_preview, preview_url)
    animated = _pick_public_media_url(live_animated, animated_url)
    return {
        "preview_url": preview,
        "thumb_url": thumb,
        "animated_url": animated,
    }


def resolve_loaded_gift_snapshot_media_urls(
    *,
    telegram_gift: TelegramGift | None = None,
    media_revision=None,
    preview_url: str = "",
    thumb_url: str = "",
    animated_url: str = "",
) -> dict[str, str]:
    """Same preference as resolve_gift_snapshot_media_urls using already loaded rows."""
    live_preview = live_thumb = live_animated = ""
    if telegram_gift is not None:
        media = gift_public_media_urls(telegram_gift)
        live_preview = media.get("preview_url") or ""
        live_thumb = media.get("thumb_url") or ""
        live_animated = media.get("animated_url") or ""

    if media_revision is not None and not _pick_public_media_url(live_preview, live_thumb):
        preview_asset = getattr(media_revision, "preview", None)
        thumb_asset = getattr(media_revision, "thumb", None)
        animated_asset = getattr(media_revision, "animated", None)
        if preview_asset:
            live_preview = live_preview or (preview_asset.url or "")
        if thumb_asset:
            live_thumb = live_thumb or (thumb_asset.url or "")
        if animated_asset:
            live_animated = live_animated or (animated_asset.url or "")

    preview = _pick_public_media_url(live_preview, preview_url)
    thumb = _pick_public_media_url(live_thumb, thumb_url, live_preview, preview_url)
    animated = _pick_public_media_url(live_animated, animated_url)
    return {
        "preview_url": preview,
        "thumb_url": thumb,
        "animated_url": animated,
    }


def gift_public_media_urls(gift: TelegramGift) -> dict[str, str]:
    gid = gift.gift_id
    preview = gift_proxy_preview_path(gid)
    thumb = gift_proxy_thumb_path(gid)
    animated = gift_proxy_animated_path(gid) if gift.is_animated else ""

    try:
        rev = gift.media_revision
    except Exception:  # noqa: BLE001
        rev = None
    if rev is not None:
        p = _revision_asset_public_url(rev.preview)
        t = _revision_asset_public_url(rev.thumb)
        a = _revision_asset_public_url(rev.animated) if gift.is_animated else ""
        if p:
            preview = p
        if t:
            thumb = t
        if a:
            animated = a

    return {
        "preview_url": preview,
        "thumb_url": thumb,
        "animated_url": animated,
    }


def _bytes_from_revision(gift: TelegramGift, *, kind: str) -> tuple[bytes, str] | None:
    """Read persisted gift bytes from MediaAsset (R2 or local disk)."""
    rev = getattr(gift, "media_revision", None)
    if rev is None:
        return None
    try:
        rev = gift.media_revision
    except Exception:  # noqa: BLE001
        return None
    asset = None
    if kind == "thumb":
        asset = rev.thumb
    elif kind == "animated":
        asset = rev.animated
    else:
        asset = rev.preview
    if not asset or not asset.file or not asset.file.name:
        return None
    name = asset.file.name.strip()
    if not name:
        return None
    try:
        from django.core.files.storage import default_storage

        if not default_storage.exists(name):
            return None
        with default_storage.open(name, "rb") as handle:
            content = handle.read()
    except Exception:  # noqa: BLE001
        logger.debug(
            "gift_storage_read_failed gift_id=%s kind=%s",
            gift.gift_id,
            kind,
            exc_info=True,
        )
        return None
    if not content:
        return None
    mime = (asset.mime_type or "").strip()
    if not mime:
        mime = "application/octet-stream"
        if name.endswith(".webp"):
            mime = "image/webp"
        elif name.endswith(".tgs"):
            mime = "application/x-tgsticker"
        elif name.endswith(".webm"):
            mime = "video/webm"
    return content, mime


def _media_cache_key(kind: str, gift_id: str) -> str:
    # v4: HQ TGS raster for preview; separate thumb for list.
    return f"gift_media_proxy_v4:{kind}:{gift_id}"


def _media_lock_key(kind: str, gift_id: str) -> str:
    return f"gift_media_lock_v4:{kind}:{gift_id}"


def _sticker_ref_from_document(sticker) -> dict[str, Any]:
    ref_bytes = getattr(sticker, "file_reference", None) or b""
    return {
        "id": int(getattr(sticker, "id", 0) or 0),
        "access_hash": int(getattr(sticker, "access_hash", 0) or 0),
        "file_reference": base64.b64encode(bytes(ref_bytes)).decode("ascii"),
        "dc_id": int(getattr(sticker, "dc_id", 0) or 0),
        "mime_type": str(getattr(sticker, "mime_type", "") or ""),
        "size": int(getattr(sticker, "size", 0) or 0),
    }


def _input_document_from_ref(ref: dict[str, Any]):
    from telethon.tl.types import InputDocument

    file_ref = ref.get("file_reference") or ""
    if isinstance(file_ref, str):
        try:
            raw = base64.b64decode(file_ref)
        except Exception:  # noqa: BLE001
            raw = b""
    else:
        raw = bytes(file_ref or b"")
    return InputDocument(
        id=int(ref.get("id") or 0),
        access_hash=int(ref.get("access_hash") or 0),
        file_reference=raw,
    )


def _valid_sticker_ref(ref: Any) -> dict[str, Any] | None:
    if not isinstance(ref, dict):
        return None
    if int(ref.get("id") or 0) <= 0 or int(ref.get("access_hash") or 0) == 0:
        return None
    if not ref.get("file_reference"):
        return None
    return ref


async def _fetch_sticker_map_async(account) -> dict[str, dict[str, Any]]:
    """One GetStarGifts → gift_id → sticker_ref (shared across all media misses).

    Include any StarGift with a sticker — not only ``_is_catalog_gift`` rows. Media
    must still resolve for gifts that briefly look sold-out / limited while they
    remain in our DB catalog.
    """
    from telethon.tl.functions.payments import GetStarGiftsRequest
    from telethon.tl.types import StarGift
    from .telethon_auth import exclusive_session_lock_yielding

    client, session_path = _client_for(account)
    out: dict[str, dict[str, Any]] = {}
    with exclusive_session_lock_yielding(session_path, timeout=90):
        client = await _ensure_connected(client, account)
        try:
            if not await client.is_user_authorized():
                raise ClientError("GIFT_ACCOUNT_UNAUTHORIZED", "Gift Telethon account is not authorized", 503)
            result = await client(GetStarGiftsRequest(hash=0))
            if result.__class__.__name__ == "StarGiftsNotModified":
                # hash=0 should always return gifts; treat NotModified as empty miss.
                logger.warning("gift_sticker_map_not_modified unexpected for hash=0")
                return out
            for gift in list(getattr(result, "gifts", None) or []):
                if not isinstance(gift, StarGift):
                    continue
                sticker = getattr(gift, "sticker", None)
                if sticker is None:
                    continue
                gid = str(getattr(gift, "id", "") or "")
                if not gid:
                    continue
                _DOCUMENT_BY_GIFT_ID[gid] = sticker
                out[gid] = _sticker_ref_from_document(sticker)
        finally:
            await client.disconnect()
    return out


def _load_shared_sticker_map(account) -> dict[str, dict[str, Any]]:
    cached = cache.get(STICKER_MAP_CACHE_KEY)
    if isinstance(cached, dict):
        return cached

    got_lock = cache.add(STICKER_MAP_LOCK_KEY, "1", timeout=STICKER_MAP_LOCK_TTL)
    if not got_lock:
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            cached = cache.get(STICKER_MAP_CACHE_KEY)
            if isinstance(cached, dict):
                return cached
            time.sleep(0.15)
        # Last resort: try again without waiting forever.
        got_lock = cache.add(STICKER_MAP_LOCK_KEY, "1", timeout=STICKER_MAP_LOCK_TTL)
        if not got_lock:
            return {}

    try:
        mapping = _run(_fetch_sticker_map_async(account)) or {}
        if mapping:
            cache.set(STICKER_MAP_CACHE_KEY, mapping, timeout=STICKER_MAP_TTL)
        return mapping
    except ClientError:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("gift_sticker_map_fetch_failed")
        return {}
    finally:
        cache.delete(STICKER_MAP_LOCK_KEY)


def _resolve_sticker_ref(gift: TelegramGift, account) -> dict[str, Any]:
    ref = _valid_sticker_ref(getattr(gift, "sticker_ref", None))
    if ref:
        return ref

    mapping = _load_shared_sticker_map(account)
    refreshed = _valid_sticker_ref(mapping.get(str(gift.gift_id)))
    if not refreshed:
        raise ClientError("GIFT_MEDIA_UNAVAILABLE", "Gift media is not available", 404)

    # Persist for next miss so we skip GetStarGifts entirely.
    try:
        TelegramGift.objects.filter(pk=gift.pk).update(sticker_ref=refreshed)
        gift.sticker_ref = refreshed
    except Exception:  # noqa: BLE001
        logger.debug("gift_sticker_ref_persist_failed gift_id=%s", gift.gift_id, exc_info=True)
    return refreshed


async def _download_with_ref_async(
    account,
    ref: dict[str, Any],
    *,
    kind: str,
    gift_id: str = "",
) -> tuple[bytes, str]:
    from .telethon_auth import exclusive_session_lock_yielding

    client, session_path = _client_for(account)
    doc = _DOCUMENT_BY_GIFT_ID.get(str(gift_id)) or _input_document_from_ref(ref)
    mime = str(ref.get("mime_type") or getattr(doc, "mime_type", "") or "").lower()
    is_tgs = "tgsticker" in mime or mime.endswith("gzip")

    with exclusive_session_lock_yielding(session_path, timeout=90):
        client = await _ensure_connected(client, account)
        try:
            if not await client.is_user_authorized():
                raise ClientError("GIFT_ACCOUNT_UNAUTHORIZED", "Gift Telethon account is not authorized", 503)

            if kind == "thumb":
                # List tiles: Telegram Document thumb (~128px) is enough.
                try:
                    thumb = await client.download_media(doc, thumb=-1, file=bytes)
                    if thumb:
                        return bytes(thumb), "image/webp"
                except Exception:  # noqa: BLE001
                    logger.debug("gift_thumb_failed gift_id=%s", gift_id, exc_info=True)
                if not is_tgs:
                    data = await client.download_media(doc, file=bytes)
                    if data:
                        if mime.startswith("image/"):
                            return bytes(data), mime
                        return bytes(data), "image/webp"
                raise ClientError("GIFT_MEDIA_UNAVAILABLE", "Gift thumb unavailable", 404)

            if kind == "preview":
                # Static stickers: full file (sharp). TGS: download bytes; HQ rasterize
                # happens AFTER the Telethon lock so thumbs/other media are not blocked.
                if not is_tgs:
                    data = await client.download_media(doc, file=bytes)
                    if data:
                        if mime.startswith("image/"):
                            return bytes(data), mime
                        return bytes(data), "image/webp"
                    raise ClientError("GIFT_MEDIA_UNAVAILABLE", "Gift preview unavailable", 404)

                data = await client.download_media(doc, file=bytes)
                if not data:
                    raise ClientError("GIFT_MEDIA_UNAVAILABLE", "Gift preview unavailable", 404)
                return bytes(data), "application/x-tgsticker"

            data = await client.download_media(doc, file=bytes)
            if not data:
                raise ClientError("GIFT_MEDIA_UNAVAILABLE", "Gift animation unavailable", 404)
            if is_tgs:
                return bytes(data), "application/x-tgsticker"
            if mime.startswith("video/"):
                return bytes(data), mime or "video/webm"
            return bytes(data), mime or "application/octet-stream"
        finally:
            await client.disconnect()


def _refresh_sticker_ref(account, gift: TelegramGift) -> dict[str, Any] | None:
    """Invalidate shared map cache and pull a fresh sticker_ref for this gift."""
    cache.delete(STICKER_MAP_CACHE_KEY)
    # Drop process-local Document so the next map load rebinds thumbs/file_ref.
    _DOCUMENT_BY_GIFT_ID.pop(str(gift.gift_id), None)
    mapping = _load_shared_sticker_map(account)
    refreshed = _valid_sticker_ref(mapping.get(str(gift.gift_id)))
    if not refreshed:
        return None
    try:
        TelegramGift.objects.filter(pk=gift.pk).update(sticker_ref=refreshed)
        gift.sticker_ref = refreshed
    except Exception:  # noqa: BLE001
        logger.debug("gift_sticker_ref_persist_failed gift_id=%s", gift.gift_id, exc_info=True)
    return refreshed


def _try_download(account, ref: dict[str, Any], *, kind: str, gift_id: str) -> tuple[bytes, str]:
    """Download once; empty/ClientError bubble up for refresh+retry policy."""
    return _run(_download_with_ref_async(account, ref, kind=kind, gift_id=gift_id))


def _download_bytes(account, gift: TelegramGift, *, kind: str) -> tuple[bytes, str]:
    ref = _resolve_sticker_ref(gift, account)
    # Ensure process-local Document (with thumbs) for sharp previews.
    if str(gift.gift_id) not in _DOCUMENT_BY_GIFT_ID:
        try:
            _load_shared_sticker_map(account)
        except ClientError:
            pass

    last_exc: BaseException | None = None
    for attempt in range(2):
        try:
            return _try_download(account, ref, kind=kind, gift_id=str(gift.gift_id))
        except ClientError as exc:
            # Empty bytes / thumb miss after a DC hop — refresh file_reference once.
            if getattr(exc, "code", "") != "GIFT_MEDIA_UNAVAILABLE" or attempt >= 1:
                raise
            last_exc = exc
            logger.info(
                "gift_media_empty_retry gift_id=%s kind=%s — refreshing sticker map",
                gift.gift_id,
                kind,
            )
        except Exception as exc:  # noqa: BLE001
            # file_reference often expires — refresh once via shared catalog map.
            last_exc = exc
            logger.info(
                "gift_media_ref_download_failed gift_id=%s kind=%s: %s — refreshing sticker map",
                gift.gift_id,
                kind,
                exc,
            )
            if attempt >= 1:
                break

        refreshed = _refresh_sticker_ref(account, gift)
        if not refreshed:
            if isinstance(last_exc, ClientError):
                raise last_exc
            raise ClientError("GIFT_MEDIA_UNAVAILABLE", "Gift media is not available", 404) from last_exc
        ref = refreshed
        time.sleep(0.2)

    if isinstance(last_exc, ClientError):
        raise last_exc
    raise ClientError("GIFT_MEDIA_UNAVAILABLE", "Gift media is not available", 404) from last_exc


def _wait_for_media_cache(cache_key: str, *, timeout: float = 8.0) -> tuple[bytes, str] | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cached = cache.get(cache_key)
        if isinstance(cached, dict) and cached.get("content"):
            return cached["content"], str(cached.get("content_type") or "application/octet-stream")
        time.sleep(0.12)
    return None


def _deliver_gift_bytes(
    gift: TelegramGift,
    *,
    kind: str,
    gid: str,
    content: bytes,
    content_type: str,
    cache_key: str,
) -> tuple[bytes, str]:
    try:
        from .gift_media import persist_proxy_download_bytes

        persist_proxy_download_bytes(
            gift,
            kind=kind,
            content=content,
            content_type=content_type,
        )
    except Exception:  # noqa: BLE001
        logger.debug(
            "gift_media_persist_failed gift_id=%s kind=%s",
            gid,
            kind,
            exc_info=True,
        )
    cache.set(
        cache_key,
        {"content": content, "content_type": content_type},
        timeout=MEDIA_CACHE_TTL,
    )
    return content, content_type


def download_gift_media(gift_id: str, *, kind: str) -> tuple[bytes, str]:
    gid = str(gift_id or "").strip()
    kind = (kind or "preview").strip().lower()
    if kind not in {"preview", "thumb", "animated"}:
        kind = "preview"
    cache_key = _media_cache_key(kind, gid)
    if cache.get(_media_negative_key(kind, gid)):
        raise ClientError("GIFT_MEDIA_UNAVAILABLE", "Gift media is busy, retry shortly", 503)

    gift = (
        TelegramGift.objects.filter(gift_id=gid)
        .select_related(
            "media_revision",
            "media_revision__preview",
            "media_revision__thumb",
            "media_revision__animated",
        )
        .first()
    )
    if not gift:
        raise ClientError("GIFT_UNAVAILABLE", "This gift is not available", 404)

    cached = cache.get(cache_key)
    if isinstance(cached, dict) and cached.get("content"):
        body = cached["content"]
        ctype = str(cached.get("content_type") or "application/octet-stream")
        return _deliver_gift_bytes(
            gift,
            kind=kind,
            gid=gid,
            content=body,
            content_type=ctype,
            cache_key=cache_key,
        )

    stored = _bytes_from_revision(gift, kind=kind)
    if stored is not None:
        return _deliver_gift_bytes(
            gift,
            kind=kind,
            gid=gid,
            content=stored[0],
            content_type=stored[1],
            cache_key=cache_key,
        )

    account = _gift_ops_account()
    if not account:
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)

    lock_key = _media_lock_key(kind, gid)
    got_lock = cache.add(lock_key, "1", timeout=MEDIA_LOCK_TTL)
    if not got_lock:
        stored = _bytes_from_revision(gift, kind=kind)
        if stored is not None:
            return _deliver_gift_bytes(
                gift,
                kind=kind,
                gid=gid,
                content=stored[0],
                content_type=stored[1],
                cache_key=cache_key,
            )
        waited = _wait_for_media_cache(cache_key)
        if waited is not None:
            return _deliver_gift_bytes(
                gift,
                kind=kind,
                gid=gid,
                content=waited[0],
                content_type=waited[1],
                cache_key=cache_key,
            )
        # Avoid stampedes: one more try after wait.
        got_lock = cache.add(lock_key, "1", timeout=MEDIA_LOCK_TTL)
        if not got_lock:
            stored = _bytes_from_revision(gift, kind=kind)
            if stored is not None:
                return _deliver_gift_bytes(
                    gift,
                    kind=kind,
                    gid=gid,
                    content=stored[0],
                    content_type=stored[1],
                    cache_key=cache_key,
                )
            cache.set(_media_negative_key(kind, gid), "1", timeout=MEDIA_NEGATIVE_CACHE_TTL)
            raise ClientError("GIFT_MEDIA_UNAVAILABLE", "Gift media is busy, retry shortly", 503)

    try:
        # Re-check after acquiring lock (winner may have finished).
        cached = cache.get(cache_key)
        if isinstance(cached, dict) and cached.get("content"):
            return _deliver_gift_bytes(
                gift,
                kind=kind,
                gid=gid,
                content=cached["content"],
                content_type=str(cached.get("content_type") or "application/octet-stream"),
                cache_key=cache_key,
            )

        stored = _bytes_from_revision(gift, kind=kind)
        if stored is not None:
            content, content_type = stored
        else:
            content, content_type = _download_bytes(account, gift, kind=kind)
        if kind == "preview" and content_type == "application/x-tgsticker":
            from .gift_media import render_tgs_preview_webp

            # CPU-heavy — run outside Telethon session lock.
            hq = render_tgs_preview_webp(content)
            if hq:
                content, content_type = hq, "image/webp"
            else:
                content, content_type = _download_bytes(account, gift, kind="thumb")
    except ClientError as exc:
        # Preview is the hottest path: if HQ fails after retries, serve list thumb.
        if kind == "preview" and getattr(exc, "code", "") == "GIFT_MEDIA_UNAVAILABLE":
            try:
                content, content_type = _download_bytes(account, gift, kind="thumb")
            except ClientError:
                cache.set(_media_negative_key(kind, gid), "1", timeout=MEDIA_NEGATIVE_CACHE_TTL)
                raise exc
        else:
            if getattr(exc, "code", "") == "GIFT_MEDIA_UNAVAILABLE":
                cache.set(_media_negative_key(kind, gid), "1", timeout=MEDIA_NEGATIVE_CACHE_TTL)
            raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("gift_media_proxy_failed gift_id=%s kind=%s", gid, kind)
        raise ClientError("GIFT_MEDIA_UNAVAILABLE", "Gift media is not available", 404) from exc
    finally:
        if got_lock:
            cache.delete(lock_key)

    return _deliver_gift_bytes(
        gift,
        kind=kind,
        gid=gid,
        content=content,
        content_type=content_type,
        cache_key=cache_key,
    )
