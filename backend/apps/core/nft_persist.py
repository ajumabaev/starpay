"""Upsert CollectibleGiftListing rows from Telethon catalog dicts."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from django.utils import timezone

from .models import CollectibleGiftListing

logger = logging.getLogger(__name__)

LAZY_PURGE_AFTER = timedelta(hours=6)


def persist_collectible_catalog(
    rows: list[dict[str, Any]],
    *,
    deactivate_missing: bool = True,
) -> dict[str, int]:
    """Upsert resale listings. Soft-delist missing slugs when ``deactivate_missing``.

    Full catalog sync (Celery) should keep ``deactivate_missing=True``.
    Single-row updates (quote / live peek) must pass ``deactivate_missing=False``
    or every other listed NFT is wiped from the browse catalog.
    """
    from .nft_catalog import ensure_facet_links
    from .nft_media import ensure_collectible_media_revision

    seen: set[str] = set()
    created = 0
    updated = 0
    now = timezone.now()
    for row in rows:
        slug = str(row.get("slug") or "").strip()
        if not slug:
            continue
        seen.add(slug)
        stars_price = int(row.get("stars_price") or 0)
        listed = stars_price > 0
        defaults = {
            "base_gift_id": int(row.get("base_gift_id") or 0),
            "num": int(row.get("num") or 0),
            "title": str(row.get("title") or "")[:256],
            "collection_name": str(row.get("collection_name") or row.get("title") or "")[:256],
            "stars_price": stars_price,
            "model": str(row.get("model") or "")[:128],
            "backdrop": str(row.get("backdrop") or "")[:128],
            "symbol": str(row.get("symbol") or "")[:128],
            "attributes_json": row.get("attributes_json") or {},
            "telegram_url": str(row.get("telegram_url") or f"https://t.me/nft/{slug}")[:200],
            "is_listed": listed,
            "synced_at": now,
        }
        listing, was_created = CollectibleGiftListing.objects.get_or_create(
            slug=slug,
            defaults={
                **defaults,
                "first_seen_at": now,
                "delisted_at": None if listed else now,
                "purge_after": None if listed else now + LAZY_PURGE_AFTER,
            },
        )
        if was_created:
            created += 1
        else:
            was_listed = bool(listing.is_listed)
            for key, value in defaults.items():
                setattr(listing, key, value)
            if listed:
                listing.delisted_at = None
                listing.purge_after = None
                if not listing.first_seen_at:
                    listing.first_seen_at = now
            elif was_listed:
                listing.delisted_at = now
                listing.purge_after = now + LAZY_PURGE_AFTER
            listing.save(
                update_fields=[
                    "base_gift_id",
                    "num",
                    "title",
                    "collection_name",
                    "stars_price",
                    "model",
                    "backdrop",
                    "symbol",
                    "attributes_json",
                    "telegram_url",
                    "is_listed",
                    "first_seen_at",
                    "delisted_at",
                    "purge_after",
                    "synced_at",
                    "updated_at",
                ]
            )
            updated += 1
        try:
            ensure_facet_links(listing)
        except Exception:  # noqa: BLE001
            logger.exception("nft_facet_link_failed slug=%s", slug)
        try:
            ensure_collectible_media_revision(listing, row)
        except Exception:  # noqa: BLE001
            logger.exception("nft_media_persist_failed slug=%s", slug)

    deactivated = 0
    if deactivate_missing and seen:
        missing = CollectibleGiftListing.objects.exclude(slug__in=seen).filter(is_listed=True)
        deactivated = missing.update(
            is_listed=False,
            delisted_at=now,
            purge_after=now + LAZY_PURGE_AFTER,
            stars_price=0,
            updated_at=now,
        )
    return {
        "created": created,
        "updated": updated,
        "deactivated": int(deactivated),
        "seen": len(seen),
    }
