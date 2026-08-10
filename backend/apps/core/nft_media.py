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


def persist_collectible_catalog(rows: list[dict[str, Any]], *, deactivate_missing: bool = True) -> dict[str, int]:
    """Back-compat re-export — implementation lives in nft_persist."""
    from .nft_persist import persist_collectible_catalog as _persist

    return _persist(rows, deactivate_missing=deactivate_missing)
