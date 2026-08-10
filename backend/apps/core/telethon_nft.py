"""Telethon helpers for Collectible Gift resale catalog + purchase (no local media persist)."""

from __future__ import annotations

import logging
import time
from typing import Any

from django.core.cache import cache

from .exceptions import ClientError
from .models import Account
from .telethon_gifts import _client_for, _run

logger = logging.getLogger(__name__)

RESALE_PAGE_LIMIT = 100
# Soft TTL: Celery sync owns refreshes; browse serves Redis only.
# Keep fresh ≈ beat interval so request-path refresh (if enabled) is rare.
RESALE_CACHE_TTL_SECONDS = 20 * 60
# Keep a stale copy longer so a Telethon blip does not empty the catalog.
RESALE_STALE_TTL_SECONDS = 60 * 60
# Cap Telethon work per gift type / overall (browse does not need the entire market).
RESALE_MAX_PAGES_PER_GIFT = 2  # ≤200 listings per base gift id
RESALE_MAX_ITEMS_TOTAL = 400
RESALE_CACHE_KEY = "nft_resale_catalog_v2"
RESALE_LOCK_KEY = "nft_resale_catalog_lock_v2"
RESALE_LOCK_TTL = 45
SLUG_CACHE_TTL = 20 * 60
SLUG_NEGATIVE_TTL = 20
SLUG_CACHE_PREFIX = "nft_resale_slug_v2:"
# Auto-discovered collectible base gift IDs (from GetStarGifts availability_resale).
AUTO_GIFT_IDS_CACHE_KEY = "nft_auto_gift_ids_v1"
AUTO_GIFT_IDS_TTL = 6 * 3600
RESALE_STAR_GIFTS_HASH_KEY = "telethon_star_gifts_resale_hash"
# Avoid Telegram flood waits: only query this many base gifts per catalog refresh.
CATALOG_GIFT_ID_CAP = 48
# Rotate which 48 collections are active on this cadence (not every soft cache TTL).
CATALOG_ROTATION_SECONDS = 30 * 60
CATALOG_ACTIVE_GIFT_IDS_KEY = "nft_catalog_active_gift_ids_v1"
CATALOG_ACTIVE_GIFT_IDS_TTL = CATALOG_ROTATION_SECONDS + 120


def _gift_ops_account() -> Account | None:
    from .services import get_gift_ops_account

    return get_gift_ops_account()


def parse_collectible_gift_ids(raw: str | None) -> list[int]:
    """Parse AppConfig nft_collections as base gift type IDs (one long per line)."""
    out: list[int] = []
    seen: set[int] = set()
    for line in (raw or "").splitlines():
        token = (line or "").strip()
        if not token or token.startswith("#"):
            continue
        token = token.split("#", 1)[0].strip().rstrip(",")
        if not token:
            continue
        # Legacy TonAPI / Fragment contract lines — skip loudly.
        if token.startswith("EQ") or token.startswith("0:") or ":" in token:
            logger.warning(
                "nft_gift_id_invalid_ton_address line=%r — use Telegram base gift type IDs, not TON addresses",
                line,
            )
            continue
        try:
            gid = int(token)
        except ValueError:
            logger.warning("nft_gift_id_invalid line=%r", line)
            continue
        if gid <= 0 or gid in seen:
            continue
        seen.add(gid)
        out.append(gid)
    return out


def _is_resale_base_gift(gift) -> bool:
    """Base gift types that have collectibles on the Stars resale market."""
    from telethon.tl.types import StarGift

    if not isinstance(gift, StarGift):
        return False
    resale = getattr(gift, "availability_resale", None)
    if resale is None:
        return False
    try:
        return int(resale) > 0
    except (TypeError, ValueError):
        return False


def get_cached_auto_gift_ids() -> list[int]:
    raw = cache.get(AUTO_GIFT_IDS_CACHE_KEY)
    if not isinstance(raw, list):
        return []
    out: list[int] = []
    seen: set[int] = set()
    for item in raw:
        try:
            gid = int(item)
        except (TypeError, ValueError):
            continue
        if gid <= 0 or gid in seen:
            continue
        seen.add(gid)
        out.append(gid)
    return out


def set_cached_auto_gift_ids(ids: list[int]) -> None:
    out: list[int] = []
    seen: set[int] = set()
    for item in ids or []:
        try:
            gid = int(item)
        except (TypeError, ValueError):
            continue
        if gid <= 0 or gid in seen:
            continue
        seen.add(gid)
        out.append(gid)
    cache.set(AUTO_GIFT_IDS_CACHE_KEY, out, timeout=AUTO_GIFT_IDS_TTL)


def resolve_nft_gift_ids(cfg=None) -> list[int]:
    """Prefer auto-discovered IDs; fall back to AppConfig.nft_collections only if auto is empty."""
    from .services import get_or_create_app_config

    config = cfg or get_or_create_app_config()
    auto = get_cached_auto_gift_ids()
    if auto:
        return auto
    return parse_collectible_gift_ids(getattr(config, "nft_collections", "") or "")


def resolve_nft_gift_ids_for_catalog(cfg=None) -> list[int]:
    """Like resolve_nft_gift_ids, but capped+rotated to keep Telethon under flood limits.

    Active subset is sticky in Redis so soft catalog TTL refreshes do not change the
    gift-id set (and thus the catalog cache key) every 90s.
    """
    cached = cache.get(CATALOG_ACTIVE_GIFT_IDS_KEY)
    if isinstance(cached, list) and cached:
        out: list[int] = []
        seen: set[int] = set()
        for item in cached:
            try:
                gid = int(item)
            except (TypeError, ValueError):
                continue
            if gid <= 0 or gid in seen:
                continue
            seen.add(gid)
            out.append(gid)
        if out:
            return out

    ids = resolve_nft_gift_ids(cfg)
    if len(ids) <= CATALOG_GIFT_ID_CAP:
        selected = ids
    else:
        offset = int(time.time() // max(1, CATALOG_ROTATION_SECONDS)) % len(ids)
        selected = (ids[offset:] + ids[:offset])[:CATALOG_GIFT_ID_CAP]
    if selected:
        cache.set(CATALOG_ACTIVE_GIFT_IDS_KEY, selected, timeout=CATALOG_ACTIVE_GIFT_IDS_TTL)
    return selected


def refresh_catalog_gift_id_selection(cfg=None, *, force: bool = False) -> list[int]:
    """Pick (or keep) the active catalog gift-id window. Used by sync."""
    if force:
        cache.delete(CATALOG_ACTIVE_GIFT_IDS_KEY)
    return resolve_nft_gift_ids_for_catalog(cfg)


async def _discover_resale_ids_async(account: Account, *, force: bool = False) -> list[int]:
    from telethon.tl.functions.payments import GetStarGiftsRequest
    from .telethon_auth import exclusive_session_lock_yielding

    client, session_path = _client_for(account)
    with exclusive_session_lock_yielding(session_path, timeout=120):
        await client.connect()
        try:
            if not await client.is_user_authorized():
                raise ClientError(
                    "GIFT_ACCOUNT_UNAUTHORIZED",
                    "Gift Telethon account is not authorized",
                    503,
                )
            if force:
                cache.delete(RESALE_STAR_GIFTS_HASH_KEY)
            cached_hash = int(cache.get(RESALE_STAR_GIFTS_HASH_KEY) or 0)
            result = await client(GetStarGiftsRequest(hash=cached_hash))
            if result.__class__.__name__ == "StarGiftsNotModified":
                existing = get_cached_auto_gift_ids()
                if existing and not force:
                    return existing
                result = await client(GetStarGiftsRequest(hash=0))
                if result.__class__.__name__ == "StarGiftsNotModified":
                    return existing
            gifts = list(getattr(result, "gifts", None) or [])
            cache.set(
                RESALE_STAR_GIFTS_HASH_KEY,
                int(getattr(result, "hash", 0) or 0),
                timeout=None,
            )
            ids: list[int] = []
            seen: set[int] = set()
            for gift in gifts:
                if not _is_resale_base_gift(gift):
                    continue
                gid = int(getattr(gift, "id", 0) or 0)
                if gid <= 0 or gid in seen:
                    continue
                seen.add(gid)
                ids.append(gid)
            return ids
        finally:
            await client.disconnect()


def discover_resale_base_gift_ids(
    *,
    account: Account | None = None,
    force: bool = False,
) -> list[int]:
    """Discover collectible base gift IDs via GetStarGifts and cache them in Redis."""
    acc = account or _gift_ops_account()
    if not acc:
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)
    ids = _run(_discover_resale_ids_async(acc, force=force)) or []
    set_cached_auto_gift_ids(ids)
    logger.info("nft_auto_gift_ids_discovered count=%s force=%s", len(ids), force)
    return ids


def fragment_nft_preview_url(slug: str, *, size: str = "medium") -> str:
    variant = "large" if str(size or "").lower() == "large" else "medium"
    return f"https://nft.fragment.com/gift/{slug}.{variant}.jpg"


def fragment_nft_animated_url(slug: str) -> str:
    return f"https://nft.fragment.com/gift/{slug}.lottie.json"


def fragment_nft_media(slug: str) -> dict[str, str]:
    s = (slug or "").strip()
    preview = fragment_nft_preview_url(s, size="medium")
    large = fragment_nft_preview_url(s, size="large")
    animated = fragment_nft_animated_url(s)
    return {
        "preview_url": large,
        "thumb_url": preview,
        "image_url": large,
        "animated_url": animated,
        "lottie_url": animated,
    }


def _stars_resale_price(gift) -> int:
    amounts = getattr(gift, "resell_amount", None) or []
    for amt in amounts:
        name = amt.__class__.__name__
        if name == "StarsTonAmount":
            continue
        if name == "StarsAmount" or hasattr(amt, "nanos"):
            return max(0, int(getattr(amt, "amount", 0) or 0))
    return 0


def _attr_name(attr) -> str:
    return str(getattr(attr, "name", "") or "").strip()


def _extract_attributes(gift) -> dict[str, Any]:
    model = ""
    backdrop = ""
    symbol = ""
    raw: list[dict[str, Any]] = []
    for attr in getattr(gift, "attributes", None) or []:
        cls = attr.__class__.__name__
        name = _attr_name(attr)
        entry: dict[str, Any] = {"type": cls, "name": name}
        if cls == "StarGiftAttributeModel":
            model = name or model
        elif cls == "StarGiftAttributeBackdrop":
            backdrop = name or backdrop
            entry["backdrop_id"] = int(getattr(attr, "backdrop_id", 0) or 0)
        elif cls == "StarGiftAttributePattern":
            symbol = name or symbol
        raw.append(entry)
    return {"model": model, "backdrop": backdrop, "symbol": symbol, "raw": raw}


def _normalize_unique_gift(gift, *, fallback_gift_id: int = 0) -> dict[str, Any] | None:
    from telethon.tl.types import StarGiftUnique

    if not isinstance(gift, StarGiftUnique):
        return None
    slug = str(getattr(gift, "slug", "") or "").strip()
    if not slug:
        return None
    stars = _stars_resale_price(gift)
    if stars <= 0:
        return None
    attrs = _extract_attributes(gift)
    title = str(getattr(gift, "title", "") or "").strip()
    num = int(getattr(gift, "num", 0) or 0)
    media = fragment_nft_media(slug)
    name = f"{title} #{num}" if title and num else (title or slug)
    return {
        "id": slug,
        "slug": slug,
        "address": slug,
        "base_gift_id": int(getattr(gift, "gift_id", fallback_gift_id) or fallback_gift_id),
        "index": num,
        "display_number": num or None,
        "num": num,
        "title": title,
        "collection_name": title,
        "name": name,
        "stars_price": stars,
        "model": attrs.get("model") or "",
        "backdrop": attrs.get("backdrop") or "",
        "symbol": attrs.get("symbol") or "",
        "attributes_json": {
            "attributes": attrs.get("raw") or [],
            "availability_issued": int(getattr(gift, "availability_issued", 0) or 0),
            "availability_total": int(getattr(gift, "availability_total", 0) or 0),
        },
        "telegram_url": f"https://t.me/nft/{slug}",
        "is_animated": True,
        **media,
    }


def _gift_ids_cache_key(gift_ids: list[int]) -> str:
    import hashlib

    raw = ",".join(str(g) for g in gift_ids)
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]
    return f"{RESALE_CACHE_KEY}:{digest}"


def _slug_cache_key(slug: str) -> str:
    return f"{SLUG_CACHE_PREFIX}{slug}"


def _index_slug_cache(rows: list[dict[str, Any]]) -> None:
    """Write per-slug entries so detail/quote avoid another Telethon round-trip."""
    if not rows:
        return
    mapping = {_slug_cache_key(str(r["slug"])): r for r in rows if r.get("slug")}
    if not mapping:
        return
    try:
        cache.set_many(mapping, timeout=SLUG_CACHE_TTL)
    except Exception:  # noqa: BLE001
        for key, value in mapping.items():
            cache.set(key, value, timeout=SLUG_CACHE_TTL)


async def _fetch_resale_catalog_async(account: Account, gift_ids: list[int]) -> list[dict[str, Any]]:
    """Round-robin pages across gift IDs so the 400-item cap is not mono-collection."""
    import asyncio

    from telethon.errors import FloodWaitError
    from telethon.tl.functions.payments import GetResaleStarGiftsRequest

    from .telethon_auth import exclusive_session_lock_yielding

    client, session_path = _client_for(account)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    states: dict[int, dict[str, Any]] = {
        int(gid): {"offset": "", "pages": 0, "done": False} for gid in gift_ids
    }
    # Shrink page size when many collections so the first wave covers more gift IDs.
    n = max(1, len(gift_ids))
    page_limit = max(1, min(RESALE_PAGE_LIMIT, RESALE_MAX_ITEMS_TOTAL // n))

    with exclusive_session_lock_yielding(session_path, timeout=180):
        await client.connect()
        try:
            if not await client.is_user_authorized():
                raise ClientError("GIFT_ACCOUNT_UNAUTHORIZED", "Gift Telethon account is not authorized", 503)
            while len(rows) < RESALE_MAX_ITEMS_TOTAL:
                progressed = False
                for gift_id in gift_ids:
                    if len(rows) >= RESALE_MAX_ITEMS_TOTAL:
                        break
                    st = states[int(gift_id)]
                    if st["done"] or int(st["pages"]) >= RESALE_MAX_PAGES_PER_GIFT:
                        continue
                    try:
                        result = await client(
                            GetResaleStarGiftsRequest(
                                gift_id=int(gift_id),
                                offset=str(st["offset"] or ""),
                                limit=page_limit,
                                sort_by_price=True,
                                stars_only=True,
                            )
                        )
                    except FloodWaitError as exc:
                        wait_s = min(int(getattr(exc, "seconds", 5) or 5), 45)
                        logger.warning(
                            "nft_resale_flood_wait gift_id=%s sleep=%ss rows=%s",
                            gift_id,
                            wait_s,
                            len(rows),
                        )
                        await asyncio.sleep(wait_s)
                        # Skip this gift for this sync wave; keep what we have.
                        st["done"] = True
                        continue
                    st["pages"] = int(st["pages"]) + 1
                    progressed = True
                    batch = list(getattr(result, "gifts", None) or [])
                    for gift in batch:
                        item = _normalize_unique_gift(gift, fallback_gift_id=int(gift_id))
                        if not item:
                            continue
                        slug = item["slug"]
                        if slug in seen:
                            continue
                        seen.add(slug)
                        rows.append(item)
                        if len(rows) >= RESALE_MAX_ITEMS_TOTAL:
                            break
                    next_offset = str(getattr(result, "next_offset", None) or "").strip()
                    if not next_offset or next_offset == st["offset"] or not batch:
                        st["done"] = True
                    else:
                        st["offset"] = next_offset
                if not progressed:
                    break
        finally:
            await client.disconnect()
    rows.sort(key=lambda r: (int(r.get("stars_price") or 0), str(r.get("slug") or "")))
    return rows


def _wait_for_lock_release(cache_key: str, *, timeout: float = 8.0) -> list[dict[str, Any]] | None:
    """Another worker is refreshing — wait briefly for fresh/stale cache."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        packed = cache.get(cache_key)
        if isinstance(packed, dict) and isinstance(packed.get("items"), list):
            return list(packed["items"])
        if isinstance(packed, list):  # legacy shape
            return list(packed)
        time.sleep(0.15)
    return None


def _unpack_catalog(packed: Any) -> list[dict[str, Any]] | None:
    if isinstance(packed, dict) and isinstance(packed.get("items"), list):
        return list(packed["items"])
    if isinstance(packed, list):
        return list(packed)
    return None


def _catalog_is_fresh(gift_ids: list[int]) -> bool:
    return bool(cache.get(f"{_gift_ids_cache_key(gift_ids)}:fresh"))


def fetch_live_resale_catalog(
    gift_ids: list[int],
    *,
    account: Account | None = None,
    use_cache: bool = True,
    allow_refresh: bool = True,
) -> list[dict[str, Any]]:
    """Live resale listings with soft-TTL cache + single-flight Telethon refresh.

    Fresh window: serve Redis only.
    Soft-stale: one worker refreshes; others keep serving the last good catalog.
    ``allow_refresh=False`` (browse API): never call Telethon — Redis only.
    On Telethon errors: prefer stale over empty/fail for browse.
    """
    if not gift_ids:
        return []
    cache_key = _gift_ids_cache_key(gift_ids)
    lock_key = f"{RESALE_LOCK_KEY}:{cache_key}"
    fresh_key = f"{cache_key}:fresh"

    stale_items: list[dict[str, Any]] | None = None
    if use_cache:
        stale_items = _unpack_catalog(cache.get(cache_key))
        if stale_items is not None and cache.get(fresh_key):
            return stale_items
        if not allow_refresh:
            # Browse path: never contend on Telethon / flood waits.
            return list(stale_items) if stale_items is not None else []

    # Single-flight: only one Telethon refresh at a time for this key.
    got_lock = cache.add(lock_key, "1", timeout=RESALE_LOCK_TTL) if use_cache else True
    if use_cache and not got_lock:
        if stale_items is not None:
            return stale_items
        waited = _wait_for_lock_release(cache_key)
        if waited is not None:
            return waited
        got_lock = cache.add(lock_key, "1", timeout=RESALE_LOCK_TTL)
        if not got_lock:
            raise ClientError("NFT_SYNC_FAILED", "Collectible catalog is busy, retry shortly", 503)

    if use_cache and got_lock:
        # Another worker may have finished while we waited for the lock.
        packed = _unpack_catalog(cache.get(cache_key))
        if packed is not None and cache.get(fresh_key):
            cache.delete(lock_key)
            return packed
        if packed is not None:
            stale_items = packed

    acc = account or _gift_ops_account()
    if not acc:
        if stale_items is not None:
            if use_cache and got_lock:
                cache.delete(lock_key)
            return stale_items
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)

    try:
        rows = _run(_fetch_resale_catalog_async(acc, gift_ids)) or []
    except ClientError:
        if stale_items is not None:
            # Avoid stampeding Telethon on persistent errors.
            if use_cache:
                cache.set(fresh_key, "1", timeout=20)
            logger.warning("nft_catalog_serving_stale after ClientError")
            return stale_items
        raise
    except Exception:  # noqa: BLE001
        logger.exception("nft_catalog_fetch_failed")
        if stale_items is not None:
            if use_cache:
                cache.set(fresh_key, "1", timeout=20)
            logger.warning("nft_catalog_serving_stale after unexpected error")
            return stale_items
        raise ClientError("NFT_SYNC_FAILED", "Failed to load collectible gifts", 502)
    finally:
        if use_cache and got_lock:
            cache.delete(lock_key)

    # Always persist after a successful Telethon pull (including forced sync).
    cache.set(
        cache_key,
        {"items": rows, "fetched_at": time.time()},
        timeout=RESALE_STALE_TTL_SECONDS,
    )
    cache.set(fresh_key, "1", timeout=RESALE_CACHE_TTL_SECONDS)
    _index_slug_cache(rows)
    return rows


async def _fetch_unique_by_slug_async(account: Account, slug: str) -> dict[str, Any] | None:
    from telethon.tl.functions.payments import GetUniqueStarGiftRequest
    from .telethon_auth import exclusive_session_lock_yielding

    client, session_path = _client_for(account)
    with exclusive_session_lock_yielding(session_path, timeout=60):
        await client.connect()
        try:
            if not await client.is_user_authorized():
                raise ClientError("GIFT_ACCOUNT_UNAUTHORIZED", "Gift Telethon account is not authorized", 503)
            result = await client(GetUniqueStarGiftRequest(slug=str(slug)))
            gift = getattr(result, "gift", None)
            return _normalize_unique_gift(gift)
        finally:
            await client.disconnect()


def fetch_live_nft_by_slug(
    slug: str,
    *,
    account: Account | None = None,
    allow_refresh: bool = True,
) -> dict[str, Any] | None:
    key = (slug or "").strip()
    if not key:
        return None

    slug_key = _slug_cache_key(key)
    cached = cache.get(slug_key)
    if cached == "__missing__":
        return None
    if isinstance(cached, dict) and cached.get("slug"):
        return cached

    acc = account or _gift_ops_account()
    if not acc:
        if not allow_refresh:
            return None
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)

    # Prefer aggregated catalog cache (browse: never refresh Telethon).
    try:
        from .services import get_or_create_app_config

        cfg = get_or_create_app_config()
        gift_ids = resolve_nft_gift_ids_for_catalog(cfg)
        if gift_ids:
            rows = fetch_live_resale_catalog(
                gift_ids,
                account=acc,
                use_cache=True,
                allow_refresh=allow_refresh,
            )
            for row in rows:
                if row.get("slug") == key:
                    cache.set(slug_key, row, timeout=SLUG_CACHE_TTL)
                    return row
            # Fresh catalog miss → do not hammer GetUnique for sold-out spam.
            if _catalog_is_fresh(gift_ids) or not allow_refresh:
                cache.set(slug_key, "__missing__", timeout=SLUG_NEGATIVE_TTL)
                return None
    except ClientError:
        if not allow_refresh:
            return None
    except Exception:  # noqa: BLE001
        logger.debug("nft_catalog_cache_lookup_failed", exc_info=True)
        if not allow_refresh:
            return None

    if not allow_refresh:
        return None

    try:
        item = _run(_fetch_unique_by_slug_async(acc, key))
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.info("nft_unique_fetch_failed slug=%s: %s", key, exc)
        item = None

    if item and int(item.get("stars_price") or 0) > 0:
        cache.set(slug_key, item, timeout=SLUG_CACHE_TTL)
        return item
    cache.set(slug_key, "__missing__", timeout=SLUG_NEGATIVE_TTL)
    return None


def invalidate_nft_catalog_cache(gift_ids: list[int] | None = None) -> None:
    """Optional admin/debug helper."""
    if gift_ids:
        key = _gift_ids_cache_key(gift_ids)
        cache.delete(key)
        cache.delete(f"{key}:fresh")
        return
    # Best-effort: cannot scan Redis keys portably; callers pass gift_ids.


# Back-compat name used by old sync command — now just live fetch without persist.
def fetch_resale_catalog_rows(
    gift_ids: list[int],
    account: Account | None = None,
) -> list[dict[str, Any]] | None:
    acc = account or _gift_ops_account()
    if not acc:
        return None
    return fetch_live_resale_catalog(gift_ids, account=acc, use_cache=False)


async def _send_resale_async(
    account: Account,
    *,
    recipient_telegram_id: int,
    slug: str,
) -> None:
    from telethon.tl.functions.payments import GetPaymentFormRequest, SendStarsFormRequest
    from telethon.tl.types import InputInvoiceStarGiftResale, InputPeerUser
    from .telethon_auth import exclusive_session_lock_yielding

    client, session_path = _client_for(account)
    with exclusive_session_lock_yielding(session_path, timeout=90):
        await client.connect()
        try:
            entity = await client.get_entity(int(recipient_telegram_id))
            peer = InputPeerUser(user_id=entity.id, access_hash=getattr(entity, "access_hash", 0) or 0)
            invoice = InputInvoiceStarGiftResale(slug=str(slug), to_id=peer)
            form = await client(GetPaymentFormRequest(invoice=invoice))
            await client(SendStarsFormRequest(form_id=form.form_id, invoice=invoice))
        finally:
            await client.disconnect()


def send_collectible_resale_via_telethon(
    account: Account,
    *,
    recipient_telegram_id: int,
    slug: str,
) -> None:
    try:
        _run(
            _send_resale_async(
                account,
                recipient_telegram_id=recipient_telegram_id,
                slug=slug,
            )
        )
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)[:200] or "Failed to buy collectible gift"
        lower = msg.lower()
        if "flood" in lower:
            raise ClientError("NFT_FLOOD_WAIT", msg, 429) from exc
        if any(tok in lower for tok in ("sold", "not available", "resale", "stargift", "invoice")):
            raise ClientError("NFT_SOLD_OUT", msg, 409) from exc
        logger.exception("send_collectible_resale_failed slug=%s", slug)
        raise ClientError("NFT_SEND_FAILED", msg, 502) from exc
