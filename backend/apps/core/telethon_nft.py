"""Telethon helpers for Collectible Gift resale catalog + purchase (no local media persist)."""

from __future__ import annotations

import logging
import time
from typing import Any

from django.core.cache import cache

from .exceptions import ClientError
from .models import Account
from .telethon_gifts import _client_for, _ensure_connected, _run

logger = logging.getLogger(__name__)

RESALE_PAGE_LIMIT = 100
# Soft TTL: Celery sync owns refreshes; browse serves Redis only.
# Keep fresh ≈ beat interval so request-path refresh (if enabled) is rare.
RESALE_CACHE_TTL_SECONDS = 20 * 60
# Keep a stale copy longer so a Telethon blip does not empty the catalog.
RESALE_STALE_TTL_SECONDS = 60 * 60
# Cap Telethon work per gift type / overall (browse does not need the entire market).
RESALE_MAX_PAGES_PER_GIFT = 2  # ≤200 listings per base gift id
RESALE_MAX_ITEMS_TOTAL = 400  # per session / shard (scales with parse-pool size)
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
# Per-session collection window; total window = CAP × authorized parse workers.
CATALOG_GIFT_ID_CAP = 48
# Hard ceiling (10 parse accounts × 48) so Redis/DB cannot explode.
CATALOG_GIFT_ID_HARD_CAP = 480
# Rotate which collections are active on this cadence (not every soft cache TTL).
CATALOG_ROTATION_SECONDS = 30 * 60
# v2: stores {ids, cap} so growing the parse pool expands the window.
CATALOG_ACTIVE_GIFT_IDS_KEY = "nft_catalog_active_gift_ids_v2"
CATALOG_ACTIVE_GIFT_IDS_TTL = CATALOG_ROTATION_SECONDS + 120


def _gift_ops_account() -> Account | None:
    from .services import get_gift_ops_account

    return get_gift_ops_account()


def _nft_catalog_account() -> Account | None:
    """Prefer NFT parse pool; fall back to gift-ops / monitor session."""
    from .services import get_nft_parse_account

    return get_nft_parse_account()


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


def effective_catalog_gift_id_cap(worker_count: int = 1) -> int:
    """Collections per sync ≈ 48 × authorized parse workers (hard-capped)."""
    n = max(1, int(worker_count or 1))
    return min(CATALOG_GIFT_ID_CAP * n, CATALOG_GIFT_ID_HARD_CAP)


def _normalize_gift_id_list(raw: Any) -> list[int]:
    out: list[int] = []
    seen: set[int] = set()
    for item in raw or []:
        try:
            gid = int(item)
        except (TypeError, ValueError):
            continue
        if gid <= 0 or gid in seen:
            continue
        seen.add(gid)
        out.append(gid)
    return out


def shard_gift_ids(gift_ids: list[int], worker_count: int) -> list[list[int]]:
    """Round-robin split so each Telethon session gets a disjoint collection set."""
    n = max(1, int(worker_count or 1))
    shards: list[list[int]] = [[] for _ in range(n)]
    for i, gid in enumerate(gift_ids):
        shards[i % n].append(int(gid))
    return shards


def resolve_nft_gift_ids_for_catalog(cfg=None, *, worker_count: int = 1) -> list[int]:
    """Like resolve_nft_gift_ids, but capped+rotated to keep Telethon under flood limits.

    Active subset is sticky in Redis so soft catalog TTL refreshes do not change the
    gift-id set (and thus the catalog cache key) every beat. ``worker_count`` scales
    the window: 1→48, 2→96, … up to ``CATALOG_GIFT_ID_HARD_CAP``.
    """
    cap = effective_catalog_gift_id_cap(worker_count)
    cached = cache.get(CATALOG_ACTIVE_GIFT_IDS_KEY)
    cached_ids: list[int] = []
    cached_cap = 0
    if isinstance(cached, dict):
        cached_ids = _normalize_gift_id_list(cached.get("ids"))
        try:
            cached_cap = int(cached.get("cap") or 0)
        except (TypeError, ValueError):
            cached_cap = 0
    elif isinstance(cached, list):
        # Legacy v1 list shape.
        cached_ids = _normalize_gift_id_list(cached)
        cached_cap = len(cached_ids)

    if cached_ids and cached_cap >= cap:
        return cached_ids[:cap]

    ids = resolve_nft_gift_ids(cfg)
    if len(ids) <= cap:
        selected = ids
    else:
        offset = int(time.time() // max(1, CATALOG_ROTATION_SECONDS)) % len(ids)
        selected = (ids[offset:] + ids[:offset])[:cap]
    if selected:
        cache.set(
            CATALOG_ACTIVE_GIFT_IDS_KEY,
            {"ids": selected, "cap": cap},
            timeout=CATALOG_ACTIVE_GIFT_IDS_TTL,
        )
    return selected


def refresh_catalog_gift_id_selection(
    cfg=None,
    *,
    force: bool = False,
    worker_count: int = 1,
) -> list[int]:
    """Pick (or keep) the active catalog gift-id window. Used by sync."""
    if force:
        cache.delete(CATALOG_ACTIVE_GIFT_IDS_KEY)
    return resolve_nft_gift_ids_for_catalog(cfg, worker_count=worker_count)


async def _discover_resale_ids_async(account: Account, *, force: bool = False) -> list[int]:
    from telethon.tl.functions.payments import GetStarGiftsRequest
    from .telethon_auth import exclusive_session_lock_yielding

    client, session_path = _client_for(account, purpose="nft_parse")
    with exclusive_session_lock_yielding(session_path, timeout=120):
        client = await _ensure_connected(client, account, purpose="nft_parse")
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
    acc = account or _nft_catalog_account()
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


FIRST_SEEN_PREFIX = "nft_first_seen_v1:"
FIRST_SEEN_TTL = 45 * 24 * 3600


def _stamp_first_seen(rows: list[dict[str, Any]]) -> None:
    """Remember when a listing first appeared in our catalog (for newest/oldest sort)."""
    if not rows:
        return
    now = time.time()
    for row in rows:
        slug = str(row.get("slug") or "").strip()
        if not slug:
            continue
        key = f"{FIRST_SEEN_PREFIX}{slug}"
        prev = cache.get(key)
        if isinstance(prev, (int, float)) and float(prev) > 0:
            row["first_seen_at"] = float(prev)
            continue
        try:
            cache.set(key, now, timeout=FIRST_SEEN_TTL)
        except Exception:  # noqa: BLE001
            pass
        row["first_seen_at"] = now


def _index_slug_cache(rows: list[dict[str, Any]]) -> None:
    """Write per-slug entries so detail/quote avoid another Telethon round-trip."""
    if not rows:
        return
    _stamp_first_seen(rows)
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

    client, session_path = _client_for(account, purpose="nft_parse")
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    states: dict[int, dict[str, Any]] = {
        int(gid): {"offset": "", "pages": 0, "done": False} for gid in gift_ids
    }
    # Shrink page size when many collections so the first wave covers more gift IDs.
    n = max(1, len(gift_ids))
    page_limit = max(1, min(RESALE_PAGE_LIMIT, RESALE_MAX_ITEMS_TOTAL // n))

    with exclusive_session_lock_yielding(session_path, timeout=180):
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
                        wait_s = min(int(getattr(exc, "seconds", 5) or 5), 15)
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

    acc = account or _nft_catalog_account()
    if not acc:
        if stale_items is not None:
            if use_cache and got_lock:
                cache.delete(lock_key)
            return stale_items
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)

    try:
        rows = _run(_fetch_resale_catalog_async(acc, gift_ids)) or []
    except ClientError as exc:
        from .services import mark_nft_parse_account_busy

        if "FLOOD" in str(exc.code or "").upper() or "flood" in str(exc).lower():
            mark_nft_parse_account_busy(acc, seconds=45)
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


def _is_transient_shard_error(exc: BaseException) -> bool:
    """Proxy blips / Telegram connect flakes — retry elsewhere, don't spam traceback."""
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return True
    msg = str(exc).lower()
    needles = (
        "proxy",
        "timed out",
        "timeout",
        "connection to telegram failed",
        "connectionerror",
        "server closed",
        "network is unreachable",
    )
    return any(n in msg for n in needles)


def fetch_resale_catalog_sharded(
    gift_ids: list[int],
    *,
    accounts: list[Account] | None = None,
) -> list[dict[str, Any]]:
    """Fetch resale pages across parse-pool sessions in parallel (one MTProto each).

    Each account gets a disjoint gift-id shard and its own ``RESALE_MAX_ITEMS_TOTAL``
    cap (~400). Results are merged by slug. One worker / empty pool keeps the
    legacy single-session path.

    Failed shards: leftovers are redistributed onto healthy workers once. If every
    worker fails the first wave, the original pairs get one short retry.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    from .services import get_gift_ops_account, get_nft_parse_accounts, mark_nft_parse_account_busy

    if not gift_ids:
        return []

    workers = [a for a in (accounts or get_nft_parse_accounts()) if a is not None]
    if not workers:
        fallback = get_gift_ops_account()
        if fallback:
            workers = [fallback]
    if not workers:
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)

    # Deduplicate by pk (monitor+gifts reuse same row).
    unique: list[Account] = []
    seen_pk: set[int] = set()
    for acc in workers:
        pk = int(getattr(acc, "pk", 0) or 0)
        if pk and pk in seen_pk:
            continue
        if pk:
            seen_pk.add(pk)
        unique.append(acc)
    workers = unique

    if len(workers) == 1:
        return fetch_live_resale_catalog(gift_ids, account=workers[0], use_cache=False)

    shards = shard_gift_ids(gift_ids, len(workers))
    pairs = [(acc, shard) for acc, shard in zip(workers, shards) if shard]
    if not pairs:
        return []

    def _fetch_one(
        acc: Account, gids: list[int]
    ) -> tuple[Account, list[int], list[dict[str, Any]], str | None]:
        try:
            rows = _run(_fetch_resale_catalog_async(acc, gids)) or []
            return acc, list(gids), list(rows), None
        except ClientError as exc:
            code = str(getattr(exc, "code", "") or "")
            if "FLOOD" in code.upper() or "flood" in str(exc).lower():
                mark_nft_parse_account_busy(acc, seconds=45)
            logger.warning(
                "nft_catalog_shard_failed account=%s gifts=%s code=%s",
                getattr(acc, "pk", None),
                len(gids),
                code or exc,
            )
            return acc, list(gids), [], code or "ClientError"
        except Exception as exc:  # noqa: BLE001
            if _is_transient_shard_error(exc):
                mark_nft_parse_account_busy(acc, seconds=30)
                logger.warning(
                    "nft_catalog_shard_transient account=%s gifts=%s err=%s",
                    getattr(acc, "pk", None),
                    len(gids),
                    str(exc)[:160],
                )
            else:
                logger.exception(
                    "nft_catalog_shard_crashed account=%s gifts=%s",
                    getattr(acc, "pk", None),
                    len(gids),
                )
            return acc, list(gids), [], str(exc)[:120]

    def _run_pairs(
        work: list[tuple[Account, list[int]]],
    ) -> list[tuple[Account, list[int], list[dict[str, Any]], str | None]]:
        if not work:
            return []
        out: list[tuple[Account, list[int], list[dict[str, Any]], str | None]] = []
        with ThreadPoolExecutor(max_workers=len(work)) as pool:
            futures = [pool.submit(_fetch_one, acc, gids) for acc, gids in work]
            for fut in as_completed(futures):
                out.append(fut.result())
        return out

    merged: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()
    ok_shards = 0
    retry_ok = 0

    def _absorb(rows: list[dict[str, Any]]) -> None:
        for row in rows:
            slug = str(row.get("slug") or "").strip()
            if not slug or slug in seen_slugs:
                continue
            seen_slugs.add(slug)
            merged.append(row)

    results = _run_pairs(pairs)
    healthy: list[Account] = []
    leftover: list[int] = []
    for acc, gids, rows, err in results:
        if err is None:
            ok_shards += 1
            healthy.append(acc)
            _absorb(rows)
        else:
            leftover.extend(gids)

    if leftover and healthy:
        retry_shards = shard_gift_ids(leftover, len(healthy))
        retry_pairs = [(acc, shard) for acc, shard in zip(healthy, retry_shards) if shard]
        logger.info(
            "nft_catalog_shard_retry gifts=%s via_healthy=%s",
            len(leftover),
            len(retry_pairs),
        )
        still: list[int] = []
        for acc, gids, rows, err in _run_pairs(retry_pairs):
            if err is None:
                retry_ok += 1
                _absorb(rows)
            else:
                still.extend(gids)
        leftover = still
    elif leftover and not healthy:
        # Flaky proxies sometimes recover on a second connect.
        logger.warning(
            "nft_catalog_shard_all_failed_retry gifts=%s workers=%s",
            len(leftover),
            len(pairs),
        )
        time.sleep(2)
        leftover = []
        for acc, gids, rows, err in _run_pairs(pairs):
            if err is None:
                retry_ok += 1
                healthy.append(acc)
                _absorb(rows)
            else:
                leftover.extend(gids)

    if leftover:
        logger.warning(
            "nft_catalog_shard_unrecovered gifts=%s remaining=%s",
            len(leftover),
            leftover[:12],
        )

    merged.sort(key=lambda r: (int(r.get("stars_price") or 0), str(r.get("slug") or "")))
    logger.info(
        "nft_catalog_sharded workers=%s shards_ok=%s retry_ok=%s gift_ids=%s items=%s",
        len(pairs),
        ok_shards,
        retry_ok,
        len(gift_ids),
        len(merged),
    )
    if not merged and ok_shards == 0 and retry_ok == 0:
        raise ClientError("NFT_SYNC_FAILED", "Failed to load collectible gifts", 502)
    return merged


async def _fetch_unique_by_slug_async(account: Account, slug: str) -> dict[str, Any] | None:
    from telethon.errors import FloodWaitError
    from telethon.tl.functions.payments import GetUniqueStarGiftRequest
    from .telethon_auth import exclusive_session_lock_yielding
    from .services import mark_nft_parse_account_busy

    client, session_path = _client_for(account, purpose="nft_parse")
    with exclusive_session_lock_yielding(session_path, timeout=60):
        client = await _ensure_connected(client, account, purpose="nft_parse")
        try:
            if not await client.is_user_authorized():
                raise ClientError("GIFT_ACCOUNT_UNAUTHORIZED", "Gift Telethon account is not authorized", 503)
            try:
                result = await client(GetUniqueStarGiftRequest(slug=str(slug)))
            except FloodWaitError as exc:
                wait_s = int(getattr(exc, "seconds", 0) or 0)
                mark_nft_parse_account_busy(account, seconds=min(max(wait_s, 5), 120))
                # Never sleep FloodWait on the request path — fail fast for the UI.
                raise ClientError(
                    "NFT_BUSY",
                    "NFT verification is briefly busy, retry in a moment",
                    503,
                ) from exc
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

    # Prefer Redis catalog only — never refresh the full catalog on this path.
    # Quote/purchase used to call allow_refresh=True here and could sleep tens of
    # seconds on FloodWait while refreshing ~100 collections on a gunicorn thread.
    try:
        from .services import get_or_create_app_config

        cfg = get_or_create_app_config()
        gift_ids = resolve_nft_gift_ids_for_catalog(cfg)
        if gift_ids:
            rows = fetch_live_resale_catalog(
                gift_ids,
                account=acc,
                use_cache=True,
                allow_refresh=False,
            )
            for row in rows:
                if row.get("slug") == key:
                    cache.set(slug_key, row, timeout=SLUG_CACHE_TTL)
                    return row
            # Fresh catalog miss → do not hammer GetUnique for sold-out spam.
            if _catalog_is_fresh(gift_ids) and not allow_refresh:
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

    # Purchase / live verify: single GetUniqueStarGift only (not full catalog).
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

    client, session_path = _client_for(account, purpose="nft_parse")
    with exclusive_session_lock_yielding(session_path, timeout=90):
        client = await _ensure_connected(client, account, purpose="nft_parse")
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


# ── Soft search expand (background only; never on browse request path) ──────

SEARCH_OVERLAY_PREFIX = "nft_search_overlay_v1:"
SEARCH_EXPAND_LOCK_KEY = "nft_search_expand_lock_v1"
SEARCH_EXPAND_LOCK_TTL = 90
SEARCH_OVERLAY_TTL = 15 * 60
SEARCH_EXPAND_MAX_GIFTS = 6
SEARCH_EXPAND_PAGE_LIMIT = 40


def _search_overlay_key(query: str) -> str:
    import hashlib

    digest = hashlib.sha1((query or "").strip().lower().encode("utf-8")).hexdigest()[:24]
    return f"{SEARCH_OVERLAY_PREFIX}{digest}"


def get_search_overlay_rows(query: str) -> list[dict[str, Any]]:
    key = _search_overlay_key(query)
    packed = cache.get(key)
    if isinstance(packed, dict) and isinstance(packed.get("items"), list):
        return list(packed["items"])
    if isinstance(packed, list):
        return list(packed)
    return []


def _fold_text(value: Any) -> str:
    import re
    import unicodedata

    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("#", " ").replace("-", " ").replace("_", " ")
    text = re.sub(r"[^\w\s]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def _row_search_fields(row: dict[str, Any]) -> list[str]:
    attrs = row.get("attributes_json") if isinstance(row.get("attributes_json"), dict) else {}
    raw_attrs = attrs.get("attributes") if isinstance(attrs, dict) else None
    extra: list[str] = []
    if isinstance(raw_attrs, list):
        for item in raw_attrs:
            if isinstance(item, dict):
                extra.append(str(item.get("name") or ""))
                extra.append(str(item.get("value") or ""))
            else:
                extra.append(str(item))
    values = [
        row.get("title"),
        row.get("name"),
        row.get("collection_name"),
        row.get("slug"),
        row.get("address"),
        row.get("id"),
        row.get("model"),
        row.get("backdrop"),
        row.get("symbol"),
        row.get("description"),
        row.get("num"),
        row.get("display_number"),
        row.get("index"),
        row.get("base_gift_id"),
        *extra,
    ]
    fields = [_fold_text(v) for v in values if v is not None and str(v).strip()]
    return [f for f in fields if f]


def _token_fuzzy_hit(token: str, field: str) -> float:
    """Score a query token against one field. Typo-tolerant, Google-ish."""
    import difflib

    if not token or not field:
        return 0.0
    if token == field:
        return 1.0
    if token in field:
        # Prefer earlier / tighter substring matches.
        idx = field.find(token)
        return 0.92 - min(idx, 40) * 0.001
    # Prefix / camel-ish: "lol" ~ "lollipop"
    if field.startswith(token) and len(token) >= 2:
        return 0.88
    # Compact compare (ignore spaces): "durovscap" ~ "durovs cap"
    compact_field = field.replace(" ", "")
    compact_token = token.replace(" ", "")
    if compact_token and compact_token in compact_field:
        return 0.86
    # Edit-distance style via SequenceMatcher (stdlib, no extra deps).
    ratio = difflib.SequenceMatcher(None, token, field).ratio()
    # Also compare against each word in the field.
    best = ratio
    for word in field.split():
        if not word:
            continue
        if token in word or word.startswith(token):
            best = max(best, 0.84)
        best = max(best, difflib.SequenceMatcher(None, token, word).ratio())
    # Threshold: short tokens need higher similarity; longer tolerate more typos.
    need = 0.78 if len(token) <= 3 else 0.68 if len(token) <= 6 else 0.62
    return best if best >= need else 0.0


def row_search_score(row: dict[str, Any], query: str) -> float:
    """Relevance score for ranking. 0 = no match."""
    q = _fold_text(query)
    if not q:
        return 1.0
    fields = _row_search_fields(row)
    if not fields:
        return 0.0
    hay = " ".join(fields)
    tokens = [t for t in q.split() if t]
    if not tokens:
        return 0.0

    # Exact full-query substring is a strong hit.
    if q in hay:
        return 120.0 + max(0, 20 - hay.find(q))

    token_scores: list[float] = []
    for token in tokens:
        best = 0.0
        for field in fields:
            best = max(best, _token_fuzzy_hit(token, field))
        # Whole-haystack fallback for multi-word fields.
        best = max(best, _token_fuzzy_hit(token, hay))
        if best <= 0:
            return 0.0
        token_scores.append(best)

    # All tokens must hit something; average keeps typo-tolerance ranking soft.
    return 40.0 + (sum(token_scores) / len(token_scores)) * 60.0


def row_matches_search_query(row: dict[str, Any], query: str) -> bool:
    return row_search_score(row, query) > 0


def maybe_enqueue_nft_search_expand(*, query: str, hit_count: int) -> bool:
    """Kick a background Telethon peek when cache search is thin. Non-blocking."""
    q = (query or "").strip()
    if len(q) < 2 or hit_count >= 12:
        return False
    # Dedupe identical expands for a few minutes.
    marker = f"{_search_overlay_key(q)}:queued"
    if not cache.add(marker, "1", timeout=120):
        return False
    try:
        from .tasks import expand_nft_search_task

        expand_nft_search_task.delay(q)
        return True
    except Exception:  # noqa: BLE001
        cache.delete(marker)
        logger.debug("nft_search_expand_enqueue_failed", exc_info=True)
        return False


async def _expand_search_async(account: Account, gift_ids: list[int], query: str) -> list[dict[str, Any]]:
    """Fetch one shallow page per gift id; filter locally. Soft on FloodWait."""
    import asyncio

    from telethon.errors import FloodWaitError
    from telethon.tl.functions.payments import GetResaleStarGiftsRequest

    from .telethon_auth import exclusive_session_lock_yielding

    client, session_path = _client_for(account, purpose="nft_parse")
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    # Short lock timeout — if catalog sync owns the session, bail (don't fight users).
    try:
        with exclusive_session_lock_yielding(session_path, timeout=8):
            client = await _ensure_connected(client, account, purpose="nft_parse")
            try:
                if not await client.is_user_authorized():
                    return []
                for gift_id in gift_ids:
                    try:
                        result = await client(
                            GetResaleStarGiftsRequest(
                                gift_id=int(gift_id),
                                offset="",
                                limit=SEARCH_EXPAND_PAGE_LIMIT,
                                sort_by_price=True,
                                stars_only=True,
                            )
                        )
                    except FloodWaitError as exc:
                        wait_s = min(int(getattr(exc, "seconds", 5) or 5), 5)
                        logger.info("nft_search_expand_flood gift_id=%s sleep=%s", gift_id, wait_s)
                        await asyncio.sleep(wait_s)
                        continue
                    for gift in list(getattr(result, "gifts", None) or []):
                        item = _normalize_unique_gift(gift, fallback_gift_id=int(gift_id))
                        if not item:
                            continue
                        slug = item["slug"]
                        if slug in seen:
                            continue
                        if not row_matches_search_query(item, query):
                            continue
                        seen.add(slug)
                        rows.append(item)
            finally:
                await client.disconnect()
    except TimeoutError:
        logger.info("nft_search_expand_skipped reason=session_busy")
        return []
    return rows


def expand_catalog_for_search(query: str) -> dict[str, Any]:
    """Background: peek inactive gift IDs for query matches; store overlay in Redis."""
    q = (query or "").strip()
    if len(q) < 2:
        return {"ok": False, "reason": "short"}
    if not cache.add(SEARCH_EXPAND_LOCK_KEY, q, timeout=SEARCH_EXPAND_LOCK_TTL):
        return {"ok": False, "reason": "busy"}
    try:
        from .services import get_or_create_app_config

        cfg = get_or_create_app_config()
        active = set(resolve_nft_gift_ids_for_catalog(cfg))
        auto = get_cached_auto_gift_ids()
        candidates = [gid for gid in auto if gid not in active][:SEARCH_EXPAND_MAX_GIFTS]
        if not candidates:
            # Rotate: take from full auto list beyond active window.
            candidates = [gid for gid in auto if gid not in active]
            if not candidates and auto:
                # All IDs already active — soft-skip Telethon.
                return {"ok": True, "items": 0, "skipped": "no_extra_ids"}
            candidates = candidates[:SEARCH_EXPAND_MAX_GIFTS]
        acc = _nft_catalog_account()
        if not acc:
            return {"ok": False, "reason": "no_account"}
        try:
            rows = _run(_expand_search_async(acc, candidates, q)) or []
        except Exception:  # noqa: BLE001
            logger.exception("nft_search_expand_failed q=%s", q[:40])
            return {"ok": False, "reason": "telethon"}
        cache.set(
            _search_overlay_key(q),
            {"items": rows, "query": q, "fetched_at": time.time()},
            timeout=SEARCH_OVERLAY_TTL,
        )
        if rows:
            _index_slug_cache(rows)
        logger.info(
            "nft_search_expand_ok q=%s gifts=%s hits=%s",
            q[:40],
            len(candidates),
            len(rows),
        )
        return {"ok": True, "items": len(rows), "gifts": len(candidates)}
    finally:
        cache.delete(SEARCH_EXPAND_LOCK_KEY)
