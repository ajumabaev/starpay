"""Persist collectible sticker bytes into MediaAsset + CollectibleMediaRevision."""

from __future__ import annotations

import logging
from typing import Any

from django.db import transaction
from django.utils import timezone

from .gift_media import digest_fallback, render_tgs_preview_webp, _preview_needs_upgrade, _store_bytes
from .models import CollectibleGiftListing, CollectibleMediaRevision

logger = logging.getLogger(__name__)


def _ensure_collectible_hq_preview(rev: CollectibleMediaRevision) -> bool:
    animated = rev.animated
    if not animated or not animated.file:
        return False
    if not _preview_needs_upgrade(rev.preview):
        return False
    try:
        tgs_bytes = bytes(animated.file.read())
    except Exception:  # noqa: BLE001
        logger.exception("nft_tgs_read_failed revision=%s", rev.pk)
        return False
    if animated.file:
        try:
            animated.file.close()
        except Exception:  # noqa: BLE001
            pass
    rendered = render_tgs_preview_webp(tgs_bytes)
    if not rendered:
        return False
    slug = ""
    try:
        slug = str(rev.listing.slug)
    except Exception:  # noqa: BLE001
        slug = str(rev.pk)
    preview_asset = _store_bytes(
        content=rendered,
        filename=f"nft_{slug}_preview.webp",
        mime="image/webp",
        title=f"NFT {slug} preview",
    )
    if rev.preview_id == preview_asset.id:
        return False
    rev.preview = preview_asset
    rev.save(update_fields=["preview"])
    return True


def ensure_collectible_media_revision(
    listing: CollectibleGiftListing,
    row: dict[str, Any],
) -> CollectibleMediaRevision | None:
    """Create a new revision when sticker file_unique_id changed; else keep current."""
    media = row.get("media") or {}
    sticker = media.get("sticker") or {}
    file_unique = str(row.get("file_unique_id") or sticker.get("file_unique_id") or "").strip()
    current = listing.media_revision
    if current and file_unique and current.telegram_file_unique_id == file_unique:
        try:
            _ensure_collectible_hq_preview(current)
        except Exception:  # noqa: BLE001
            logger.exception("nft_hq_preview_upgrade_failed slug=%s", listing.slug)
        return current
    if not sticker.get("content"):
        return current

    preview_asset = None
    thumb_asset = None
    animated_asset = None
    content = sticker["content"]
    ext = sticker.get("ext") or "webp"
    mime = "application/x-tgsticker" if ext == "tgs" else f"image/{ext}"
    slug = listing.slug
    if ext == "tgs":
        animated_asset = _store_bytes(
            content=content,
            filename=f"nft_{slug}.tgs",
            mime=mime,
            title=f"NFT {slug} animated",
        )
        thumb = media.get("thumb") or {}
        if thumb.get("content"):
            thumb_asset = _store_bytes(
                content=thumb["content"],
                filename=f"nft_{slug}_thumb.webp",
                mime="image/webp",
                title=f"NFT {slug} thumb",
            )
        rendered = render_tgs_preview_webp(content)
        if rendered:
            preview_asset = _store_bytes(
                content=rendered,
                filename=f"nft_{slug}_preview.webp",
                mime="image/webp",
                title=f"NFT {slug} preview",
            )
        else:
            preview_asset = thumb_asset
    else:
        preview_asset = _store_bytes(
            content=content,
            filename=f"nft_{slug}.{ext}",
            mime=mime if mime.startswith("image/") else "image/webp",
            title=f"NFT {slug}",
        )
        thumb = media.get("thumb") or {}
        if thumb.get("content"):
            thumb_asset = _store_bytes(
                content=thumb["content"],
                filename=f"nft_{slug}_thumb.webp",
                mime="image/webp",
                title=f"NFT {slug} thumb",
            )
        else:
            thumb_asset = preview_asset

    with transaction.atomic():
        rev = CollectibleMediaRevision.objects.create(
            listing=listing,
            preview=preview_asset,
            thumb=thumb_asset,
            animated=animated_asset,
            telegram_file_unique_id=file_unique or digest_fallback(content),
        )
        listing.media_revision = rev
        listing.save(update_fields=["media_revision", "updated_at"])
    return rev


def persist_collectible_catalog(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Upsert resale listings. Soft-deactivate missing slugs. Never hard-delete."""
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
            "is_listed": stars_price > 0,
            "synced_at": now,
        }
        listing, was_created = CollectibleGiftListing.objects.get_or_create(
            slug=slug,
            defaults=defaults,
        )
        if was_created:
            created += 1
        else:
            for key, value in defaults.items():
                setattr(listing, key, value)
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
                    "synced_at",
                    "updated_at",
                ]
            )
            updated += 1
        try:
            ensure_collectible_media_revision(listing, row)
        except Exception:  # noqa: BLE001
            logger.exception("nft_media_persist_failed slug=%s", slug)

    missing = (
        CollectibleGiftListing.objects.exclude(slug__in=seen)
        if seen
        else CollectibleGiftListing.objects.all()
    )
    deactivated = missing.filter(is_listed=True).update(is_listed=False, updated_at=now)
    return {
        "created": created,
        "updated": updated,
        "deactivated": int(deactivated),
        "seen": len(seen),
    }
