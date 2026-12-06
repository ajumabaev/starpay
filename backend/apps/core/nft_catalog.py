"""DB-backed Collectible NFT catalog: serialize, search, facets, lazy purge.

Legacy Telegram collectible *resale* catalog (not user inventory marketplace).
When ``NFT_CATALOG_ARCHIVED`` is True the feature is hard-off: APIs empty,
Celery sync no-ops, admin UI hidden — code remains for a future revive.
"""

from __future__ import annotations

import logging
import re
from datetime import timedelta
from typing import Any

from django.db.models import Q, QuerySet
from django.utils import timezone

from .models import (
    CollectibleGiftListing,
    NftGiftBackdrop,
    NftGiftCollection,
    NftGiftModel,
    NftGiftSymbol,
)
from .telethon_nft import row_search_score

logger = logging.getLogger(__name__)

# Flip to False (+ restore AppConfig admin fields) to revive the legacy catalog.
NFT_CATALOG_ARCHIVED = True

LAZY_PURGE_AFTER = timedelta(hours=6)
LAZY_CACHE_COOLDOWN = timedelta(minutes=15)


def is_nft_catalog_enabled(cfg=None) -> bool:
    """Runtime gate for the legacy collectible resale catalog."""
    if NFT_CATALOG_ARCHIVED:
        return False
    if cfg is None:
        from .services import get_or_create_app_config

        cfg = get_or_create_app_config()
    return bool(getattr(cfg, "nft_catalog_enabled", False))


def soft_delist_listing(listing: CollectibleGiftListing, *, now=None) -> None:
    now = now or timezone.now()
    listing.is_listed = False
    listing.delisted_at = now
    listing.purge_after = now + LAZY_PURGE_AFTER
    listing.stars_price = 0
    listing.save(
        update_fields=[
            "is_listed",
            "delisted_at",
            "purge_after",
            "stars_price",
            "updated_at",
        ]
    )


def soft_delist_by_slug(slug: str) -> CollectibleGiftListing | None:
    listing = CollectibleGiftListing.objects.filter(slug=(slug or "").strip()).first()
    if listing and listing.is_listed:
        soft_delist_listing(listing)
    return listing


def ensure_facet_links(listing: CollectibleGiftListing) -> None:
    """Upsert facet rows and attach FKs on the listing (denormalized strings stay)."""
    changed: list[str] = []
    base_id = int(listing.base_gift_id or 0)
    name = (listing.collection_name or listing.title or "").strip()[:256]
    if base_id:
        coll, _ = NftGiftCollection.objects.get_or_create(
            base_gift_id=base_id,
            defaults={"name": name or str(base_id), "is_active": True},
        )
        if name and coll.name != name:
            coll.name = name
            coll.is_active = True
            coll.save(update_fields=["name", "is_active", "updated_at"])
        elif not coll.is_active:
            coll.is_active = True
            coll.save(update_fields=["is_active", "updated_at"])
        if listing.collection_ref_id != coll.id:
            listing.collection_ref = coll
            changed.append("collection_ref")

    for attr, model_cls, field in (
        ("model", NftGiftModel, "model_ref"),
        ("backdrop", NftGiftBackdrop, "backdrop_ref"),
        ("symbol", NftGiftSymbol, "symbol_ref"),
    ):
        raw = (getattr(listing, attr) or "").strip()[:128]
        if not raw:
            if getattr(listing, f"{field}_id"):
                setattr(listing, field, None)
                changed.append(field)
            continue
        row, _ = model_cls.objects.get_or_create(name=raw, defaults={"is_active": True})
        if not row.is_active:
            row.is_active = True
            row.save(update_fields=["is_active", "updated_at"])
        if getattr(listing, f"{field}_id") != row.id:
            setattr(listing, field, row)
            changed.append(field)

    if changed:
        listing.save(update_fields=[*changed, "updated_at"])


def listing_to_api_dict(listing: CollectibleGiftListing) -> dict[str, Any]:
    slug = listing.slug
    # Same-origin proxy URLs — Fragment CDN has no CORS and is blocked in Telegram WebView.
    preview = f"/api/nfts/{slug}/preview-image"
    large = f"{preview}?size=large"
    animated = f"/api/nfts/{slug}/lottie"
    name = listing.display_name()
    return {
        "id": slug,
        "slug": slug,
        "address": slug,
        "base_gift_id": int(listing.base_gift_id or 0),
        "index": int(listing.num or 0),
        "display_number": int(listing.num or 0) or None,
        "num": int(listing.num or 0),
        "title": listing.title or "",
        "collection_name": listing.collection_name or listing.title or "",
        "name": name,
        "stars_price": int(listing.stars_price or 0),
        "model": listing.model or "",
        "backdrop": listing.backdrop or "",
        "symbol": listing.symbol or "",
        "attributes_json": listing.attributes_json or {},
        "telegram_url": listing.telegram_url or f"https://t.me/nft/{slug}",
        "is_animated": True,
        "is_listed": bool(listing.is_listed),
        "first_seen_at": listing.first_seen_at.timestamp() if listing.first_seen_at else None,
        "preview_url": large,
        "thumb_url": preview,
        "image_url": large,
        "animated_url": animated,
        "lottie_url": animated,
    }


def active_listings_qs() -> QuerySet[CollectibleGiftListing]:
    return CollectibleGiftListing.objects.filter(is_listed=True, stars_price__gt=0)


# Sticky browse order: one Redis slug-list per (user, browse-context) for a few hours.
NFT_MIX_SESSION_TTL = 3 * 3600
# Default mix: cheap appears most often; mid/high (exclusive) still show up.
# Weights are relative (cheap : mid : expensive).
MIX_TIER_WEIGHTS = (60, 25, 15)


def browse_context_key(
    *,
    sort: str = "mix",
    q: str = "",
    collections: list[str] | None = None,
    models: list[str] | None = None,
    backdrops: list[str] | None = None,
    symbols: list[str] | None = None,
) -> str:
    """Stable short key for one user action (default mix / filter / search / sort combo)."""
    import hashlib

    def _norm(values: list[str] | None) -> str:
        return ",".join(sorted({(v or "").strip().lower() for v in (values or []) if (v or "").strip()}))

    raw = "|".join(
        [
            (sort or "mix").strip().lower() or "mix",
            (q or "").strip().lower(),
            _norm(collections),
            _norm(models),
            _norm(backdrops),
            _norm(symbols),
        ]
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def _collection_group_key(row: dict[str, Any]) -> str:
    gid = row.get("base_gift_id")
    if gid is not None and str(gid).strip() != "":
        return f"id:{gid}"
    name = (row.get("collection_name") or row.get("title") or "").strip().lower()
    return f"name:{name}" if name else "other"


def _collection_round_robin(rows: list[dict[str, Any]], *, seed: int | None) -> list[dict[str, Any]]:
    """Round-robin across collections; within each collection cheapest first."""
    import random
    from collections import OrderedDict, deque

    buckets: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
    for row in rows:
        key = _collection_group_key(row)
        buckets.setdefault(key, []).append(row)

    keys = list(buckets.keys())
    if seed is not None and len(keys) > 1:
        rng = random.Random(int(seed) & 0xFFFFFFFF)
        rng.shuffle(keys)

    queues: list[deque[dict[str, Any]]] = []
    for key in keys:
        items = buckets[key]
        items.sort(key=lambda r: (int(r.get("stars_price") or 0), str(r.get("slug") or "")))
        queues.append(deque(items))

    mixed: list[dict[str, Any]] = []
    while queues:
        nxt: list[deque[dict[str, Any]]] = []
        for q in queues:
            if not q:
                continue
            mixed.append(q.popleft())
            if q:
                nxt.append(q)
        queues = nxt
    return mixed


def _price_tier_bounds(rows: list[dict[str, Any]]) -> tuple[int, int]:
    """Return (p50, p80) stars thresholds for cheap / mid / expensive tiers."""
    prices = sorted(int(r.get("stars_price") or 0) for r in rows if int(r.get("stars_price") or 0) > 0)
    if not prices:
        return 0, 0
    n = len(prices)
    p50 = prices[max(0, (n - 1) // 2)]
    p80 = prices[max(0, min(n - 1, int(n * 0.8)))]
    if p80 < p50:
        p80 = p50
    return int(p50), int(p80)


def _split_price_tiers(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    p50, p80 = _price_tier_bounds(rows)
    cheap: list[dict[str, Any]] = []
    mid: list[dict[str, Any]] = []
    high: list[dict[str, Any]] = []
    for row in rows:
        price = int(row.get("stars_price") or 0)
        if price <= p50:
            cheap.append(row)
        elif price <= p80:
            mid.append(row)
        else:
            high.append(row)
    # Degenerate catalogs (all same price): keep everything in cheap.
    if not mid and not high:
        return cheap or list(rows), [], []
    return cheap, mid, high


def _weighted_tier_interleave(
    cheap: list[dict[str, Any]],
    mid: list[dict[str, Any]],
    high: list[dict[str, Any]],
    *,
    seed: int | None,
    weights: tuple[int, int, int] = MIX_TIER_WEIGHTS,
) -> list[dict[str, Any]]:
    """Draw from tier queues with cheap-heavy weights until empty."""
    import random
    from collections import deque

    bags = {
        "c": deque(cheap),
        "m": deque(mid),
        "h": deque(high),
    }
    weight_map = {"c": int(weights[0]), "m": int(weights[1]), "h": int(weights[2])}
    rng = random.Random((int(seed) if seed is not None else 0) & 0xFFFFFFFF)
    out: list[dict[str, Any]] = []
    while True:
        available = [k for k, q in bags.items() if q]
        if not available:
            break
        if len(available) == 1:
            out.extend(bags[available[0]])
            bags[available[0]].clear()
            break
        w = [max(1, weight_map[k]) for k in available]
        pick = rng.choices(available, weights=w, k=1)[0]
        out.append(bags[pick].popleft())
    return out


def _mix_nft_rows_seeded(rows: list[dict[str, Any]], *, seed: int | None) -> list[dict[str, Any]]:
    """Collection-diverse mix with cheap-preferring price tiers.

    - Within a collection: cheapest first
    - Across collections: round-robin inside each price tier
    - Across tiers: weighted draws (default ~60% cheap / 25% mid / 15% expensive)
      so exclusive/high floors still appear, but less often than bargains.
    """
    if not rows:
        return []
    if len(rows) == 1:
        return list(rows)

    cheap, mid, high = _split_price_tiers(list(rows))
    base = int(seed) & 0xFFFFFFFF if seed is not None else 0
    cheap_m = _collection_round_robin(cheap, seed=base ^ 0x11111111 if seed is not None else None)
    mid_m = _collection_round_robin(mid, seed=base ^ 0x22222222 if seed is not None else None)
    high_m = _collection_round_robin(high, seed=base ^ 0x33333333 if seed is not None else None)
    return _weighted_tier_interleave(cheap_m, mid_m, high_m, seed=seed)


def sticky_listing_order(
    rows: list[dict[str, Any]],
    *,
    user_id: int,
    context: str,
    mode: str = "mix",
) -> list[dict[str, Any]]:
    """Keep a per-user order for one browse context (TTL).

    ``mode=mix`` — first visit builds a seeded collection round-robin.
    ``mode=identity`` — first visit keeps the incoming order (e.g. search score).

    Returning to the same context restores slug order; new listings append at the end.
    Different contexts (filters / search / sort) never overwrite each other.
    """
    from django.core.cache import cache

    uid = int(user_id or 0)
    ctx = (context or "default").strip() or "default"
    cache_key = f"nft_user_mix_v3:{uid}:{ctx}"

    by_slug: dict[str, dict[str, Any]] = {}
    for row in rows:
        slug = str(row.get("slug") or "").strip()
        if slug:
            by_slug[slug] = row
    if not by_slug:
        return list(rows)

    packed = cache.get(cache_key)
    if isinstance(packed, dict) and isinstance(packed.get("slugs"), list):
        prev_slugs = [str(s).strip() for s in packed["slugs"] if str(s or "").strip()]
        seed = int(packed.get("seed") or (uid * 2654435761) & 0xFFFFFFFF)
        ordered = [by_slug[s] for s in prev_slugs if s in by_slug]
        seen = {str(r.get("slug") or "") for r in ordered}
        leftovers = [row for slug, row in by_slug.items() if slug not in seen]
        if leftovers:
            if mode == "mix":
                leftovers = _mix_nft_rows_seeded(leftovers, seed=seed ^ 0x9E3779B9)
            ordered.extend(leftovers)
        # Persist previous universe + new slugs (keep ghost slugs so order survives soft gaps).
        persisted: list[str] = []
        seen_p: set[str] = set()
        for s in prev_slugs:
            if s not in seen_p:
                persisted.append(s)
                seen_p.add(s)
        for row in ordered:
            s = str(row.get("slug") or "").strip()
            if s and s not in seen_p:
                persisted.append(s)
                seen_p.add(s)
        cache.set(cache_key, {"slugs": persisted, "seed": seed}, timeout=NFT_MIX_SESSION_TTL)
        return ordered

    seed = (uid * 2654435761) & 0xFFFFFFFF
    if mode == "mix":
        mixed = _mix_nft_rows_seeded(list(by_slug.values()), seed=seed)
    else:
        mixed = list(by_slug.values()) if not rows else [by_slug[s] for s in (
            str(r.get("slug") or "").strip() for r in rows
        ) if s in by_slug]
        # Dedupe while preserving caller order.
        seen_m: set[str] = set()
        uniq: list[dict[str, Any]] = []
        for row in mixed:
            s = str(row.get("slug") or "")
            if s and s not in seen_m:
                uniq.append(row)
                seen_m.add(s)
        mixed = uniq
    cache.set(
        cache_key,
        {"slugs": [str(r.get("slug") or "") for r in mixed], "seed": seed},
        timeout=NFT_MIX_SESSION_TTL,
    )
    return mixed


def apply_facet_filters(
    qs: QuerySet[CollectibleGiftListing],
    *,
    collections: list[str],
    models: list[str],
    backdrops: list[str],
    symbols: list[str],
) -> QuerySet[CollectibleGiftListing]:
    if collections:
        q = Q()
        for c in collections:
            q |= Q(collection_name__iexact=c)
            try:
                gid = int(c)
                q |= Q(base_gift_id=gid) | Q(collection_ref__base_gift_id=gid)
            except (TypeError, ValueError):
                pass
        qs = qs.filter(q)
    if models:
        model_q = Q()
        for m in models:
            model_q |= Q(model__iexact=m) | Q(model_ref__name__iexact=m)
        qs = qs.filter(model_q)
    if backdrops:
        bq = Q()
        for b in backdrops:
            bq |= Q(backdrop__iexact=b) | Q(backdrop_ref__name__iexact=b)
        qs = qs.filter(bq)
    if symbols:
        sq = Q()
        for s in symbols:
            sq |= Q(symbol__iexact=s) | Q(symbol_ref__name__iexact=s)
        qs = qs.filter(sq)
    return qs


def filter_listings_by_query(
    listings: list[CollectibleGiftListing],
    query: str,
) -> list[tuple[float, CollectibleGiftListing]]:
    q = (query or "").strip()
    if not q:
        return [(1.0, row) for row in listings]
    scored: list[tuple[float, CollectibleGiftListing]] = []
    for row in listings:
        blob = {
            "title": row.title or "",
            "name": row.display_name(),
            "collection_name": row.collection_name or "",
            "slug": row.slug,
            "model": row.model or "",
            "backdrop": row.backdrop or "",
            "symbol": row.symbol or "",
            "num": row.num,
            "display_number": row.num,
            "base_gift_id": row.base_gift_id,
            "attributes_json": row.attributes_json or {},
        }
        score = row_search_score(blob, q)
        if score > 0:
            scored.append((score, row))
    return scored


def sort_listing_rows(
    rows: list[CollectibleGiftListing],
    *,
    sort: str,
    score_by_slug: dict[str, float] | None = None,
    user_id: int = 0,
    context: str = "default",
) -> list[CollectibleGiftListing]:
    sort_key = (sort or "mix").strip().lower()
    sticky_mode = "identity"
    if sort_key == "price_desc":
        rows.sort(key=lambda r: (int(r.stars_price or 0), str(r.slug or "")), reverse=True)
    elif sort_key == "price_asc":
        rows.sort(key=lambda r: (int(r.stars_price or 0), str(r.slug or "")))
    elif sort_key == "newest":
        rows.sort(
            key=lambda r: (
                r.first_seen_at.timestamp() if r.first_seen_at else float(r.num or 0),
                str(r.slug or ""),
            ),
            reverse=True,
        )
    elif sort_key == "oldest":
        rows.sort(
            key=lambda r: (
                r.first_seen_at.timestamp() if r.first_seen_at else float(r.num or 0),
                str(r.slug or ""),
            ),
        )
    elif sort_key == "num_asc":
        rows.sort(key=lambda r: (int(r.num or 0), str(r.slug or "")))
    elif sort_key == "num_desc":
        rows.sort(key=lambda r: (int(r.num or 0), str(r.slug or "")), reverse=True)
    elif sort_key == "mix" and score_by_slug:
        rows.sort(
            key=lambda r: (
                -(score_by_slug.get(r.slug, 0.0)),
                int(r.stars_price or 0),
                str(r.slug or ""),
            )
        )
    elif sort_key == "mix":
        sticky_mode = "mix"
    else:
        rows.sort(key=lambda r: (int(r.stars_price or 0), str(r.slug or "")))

    payloads = [
        {
            "slug": r.slug,
            "stars_price": r.stars_price,
            "base_gift_id": r.base_gift_id,
            "collection_name": r.collection_name,
        }
        for r in rows
    ]
    mixed = sticky_listing_order(
        payloads,
        user_id=user_id,
        context=context,
        mode=sticky_mode,
    )
    by_slug = {r.slug: r for r in rows}
    return [by_slug[p["slug"]] for p in mixed if p.get("slug") in by_slug]


def facets_payload() -> dict[str, Any]:
    collections = list(
        NftGiftCollection.objects.filter(is_active=True).order_by("name")[:120]
    )
    models = list(NftGiftModel.objects.filter(is_active=True).order_by("name")[:80])
    backdrops = list(NftGiftBackdrop.objects.filter(is_active=True).order_by("name")[:80])
    symbols = list(NftGiftSymbol.objects.filter(is_active=True).order_by("name")[:80])
    return {
        "collections": [
            {"address": str(c.base_gift_id), "name": c.name or str(c.base_gift_id)}
            for c in collections
        ],
        "models": [m.name for m in models],
        "backdrops": [b.name for b in backdrops],
        "symbols": [s.name for s in symbols],
    }


def sync_nft_facets_from_listings() -> dict[str, int]:
    """Refresh facet tables from current listings; deactivate unused."""
    now = timezone.now()
    coll_seen: set[int] = set()
    model_seen: set[str] = set()
    backdrop_seen: set[str] = set()
    symbol_seen: set[str] = set()

    for row in active_listings_qs().iterator(chunk_size=400):
        try:
            ensure_facet_links(row)
        except Exception:  # noqa: BLE001
            logger.exception("nft_facet_sync_row_failed slug=%s", row.slug)
            continue
        if row.base_gift_id:
            coll_seen.add(int(row.base_gift_id))
        if row.model:
            model_seen.add(row.model.strip())
        if row.backdrop:
            backdrop_seen.add(row.backdrop.strip())
        if row.symbol:
            symbol_seen.add(row.symbol.strip())

    deactivated = 0
    deactivated += (
        NftGiftCollection.objects.exclude(base_gift_id__in=coll_seen or {-1})
        .filter(is_active=True)
        .update(is_active=False, updated_at=now)
    )
    deactivated += (
        NftGiftModel.objects.exclude(name__in=model_seen or {"__none__"})
        .filter(is_active=True)
        .update(is_active=False, updated_at=now)
    )
    deactivated += (
        NftGiftBackdrop.objects.exclude(name__in=backdrop_seen or {"__none__"})
        .filter(is_active=True)
        .update(is_active=False, updated_at=now)
    )
    deactivated += (
        NftGiftSymbol.objects.exclude(name__in=symbol_seen or {"__none__"})
        .filter(is_active=True)
        .update(is_active=False, updated_at=now)
    )
    return {
        "collections": len(coll_seen),
        "models": len(model_seen),
        "backdrops": len(backdrop_seen),
        "symbols": len(symbol_seen),
        "deactivated": int(deactivated),
    }


def purge_delisted_listings(*, limit: int = 200) -> dict[str, int]:
    """Hard-delete listings past purge_after; clear stale slug caches gradually."""
    from django.core.cache import cache

    from .telethon_nft import _slug_cache_key

    now = timezone.now()
    # Soft cache invalidation for recently delisted (still within purge window).
    recent = CollectibleGiftListing.objects.filter(
        is_listed=False,
        delisted_at__lte=now - LAZY_CACHE_COOLDOWN,
        purge_after__gt=now,
    ).order_by("delisted_at")[:limit]
    cache_cleared = 0
    for row in recent:
        try:
            cache.delete(_slug_cache_key(row.slug))
            cache_cleared += 1
        except Exception:  # noqa: BLE001
            pass

    doomed = list(
        CollectibleGiftListing.objects.filter(
            is_listed=False,
            purge_after__isnull=False,
            purge_after__lte=now,
        ).order_by("purge_after")[:limit]
    )
    deleted = 0
    for row in doomed:
        slug = row.slug
        try:
            cache.delete(_slug_cache_key(slug))
        except Exception:  # noqa: BLE001
            pass
        row.delete()
        deleted += 1
    return {"cache_cleared": cache_cleared, "deleted": deleted}


def db_search_prefilter(qs: QuerySet[CollectibleGiftListing], query: str) -> QuerySet[CollectibleGiftListing]:
    """Cheap SQL prefilter before fuzzy scoring (avoids loading entire catalog)."""
    q = (query or "").strip()
    if not q:
        return qs
    tokens = [t for t in re.split(r"\s+", q) if t][:5]
    if not tokens:
        return qs
    combined = Q()
    for token in tokens:
        part = (
            Q(title__icontains=token)
            | Q(collection_name__icontains=token)
            | Q(slug__icontains=token)
            | Q(model__icontains=token)
            | Q(backdrop__icontains=token)
            | Q(symbol__icontains=token)
        )
        if token.isdigit():
            part |= Q(num=int(token)) | Q(base_gift_id=int(token))
        combined &= part
    return qs.filter(combined)
