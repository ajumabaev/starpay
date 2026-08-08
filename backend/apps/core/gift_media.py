"""Persist gift sticker/thumb bytes into MediaAsset + GiftMediaRevision."""

from __future__ import annotations

import hashlib
import logging
from io import BytesIO
from typing import Any

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from .models import GiftMediaRevision, MediaAsset, MediaKind, TelegramGift

logger = logging.getLogger(__name__)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _store_bytes(*, content: bytes, filename: str, mime: str, title: str) -> MediaAsset:
    digest = _sha256(content)
    existing = MediaAsset.objects.filter(sha256=digest).first()
    if existing:
        return existing
    kind = MediaKind.IMAGE
    if filename.endswith(".tgs") or "tgsticker" in mime:
        kind = MediaKind.FILE
    elif mime.startswith("video/"):
        kind = MediaKind.VIDEO
    asset = MediaAsset(
        title=title[:128],
        kind=kind,
        sha256=digest,
        mime_type=mime,
        size_bytes=len(content),
        is_validated=True,
        metadata={"source": "telegram_gift"},
    )
    # Dimensions for images
    if kind == MediaKind.IMAGE:
        try:
            from PIL import Image

            img = Image.open(BytesIO(content))
            asset.width, asset.height = img.size
        except Exception:  # noqa: BLE001
            pass
    asset.file.save(filename, ContentFile(content), save=False)
    asset.save()
    return asset


def ensure_media_revision(gift: TelegramGift, row: dict[str, Any]) -> GiftMediaRevision | None:
    """Create a new revision when sticker file_unique_id changed; else keep current."""
    media = row.get("media") or {}
    sticker = media.get("sticker") or {}
    file_unique = str(row.get("file_unique_id") or sticker.get("file_unique_id") or "").strip()
    current = gift.media_revision
    if current and file_unique and current.telegram_file_unique_id == file_unique:
        return current
    if not sticker.get("content"):
        return current

    preview_asset = None
    thumb_asset = None
    animated_asset = None
    content = sticker["content"]
    ext = sticker.get("ext") or "webp"
    mime = "application/x-tgsticker" if ext == "tgs" else f"image/{ext}"
    if ext == "tgs":
        animated_asset = _store_bytes(
            content=content,
            filename=f"gift_{gift.gift_id}.tgs",
            mime=mime,
            title=f"Gift {gift.gift_id} animated",
        )
        thumb = media.get("thumb") or {}
        if thumb.get("content"):
            thumb_asset = _store_bytes(
                content=thumb["content"],
                filename=f"gift_{gift.gift_id}_thumb.webp",
                mime="image/webp",
                title=f"Gift {gift.gift_id} thumb",
            )
            preview_asset = thumb_asset
        else:
            # No raster frame without rlottie — FE uses TGS; leave preview empty.
            preview_asset = None
    else:
        preview_asset = _store_bytes(
            content=content,
            filename=f"gift_{gift.gift_id}.{ext}",
            mime=mime if mime.startswith("image/") else "image/webp",
            title=f"Gift {gift.gift_id}",
        )
        thumb = media.get("thumb") or {}
        if thumb.get("content"):
            thumb_asset = _store_bytes(
                content=thumb["content"],
                filename=f"gift_{gift.gift_id}_thumb.webp",
                mime="image/webp",
                title=f"Gift {gift.gift_id} thumb",
            )
        else:
            thumb_asset = preview_asset

    with transaction.atomic():
        rev = GiftMediaRevision.objects.create(
            gift=gift,
            preview=preview_asset,
            thumb=thumb_asset,
            animated=animated_asset,
            telegram_file_unique_id=file_unique or digest_fallback(content),
        )
        gift.media_revision = rev
        gift.save(update_fields=["media_revision", "updated_at"])
    return rev


def digest_fallback(content: bytes) -> str:
    return _sha256(content)[:32]


def persist_gift_catalog(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Upsert unlimited gifts. Never overwrite admin titles. Never hard-delete."""
    seen: set[str] = set()
    created = 0
    updated = 0
    now = timezone.now()
    for row in rows:
        gift_id = str(row.get("gift_id") or "").strip()
        if not gift_id:
            continue
        seen.add(gift_id)
        star_count = int(row.get("star_count") or 0)
        is_animated = bool(row.get("is_animated"))
        gift, was_created = TelegramGift.objects.get_or_create(
            gift_id=gift_id,
            defaults={
                "star_count": star_count,
                "is_animated": is_animated,
                "is_available": False,
                "telegram_present": True,
                "synced_at": now,
            },
        )
        if was_created:
            created += 1
        else:
            fields = ["synced_at", "telegram_present", "updated_at"]
            gift.star_count = star_count
            gift.is_animated = is_animated
            gift.telegram_present = True
            gift.synced_at = now
            # Do not touch titles / is_available here (save() may clear availability if titles incomplete).
            gift.save(update_fields=["star_count", "is_animated", *fields])
            updated += 1
        try:
            ensure_media_revision(gift, row)
        except Exception:  # noqa: BLE001
            logger.exception("gift_media_persist_failed gift_id=%s", gift_id)

    missing = TelegramGift.objects.exclude(gift_id__in=seen) if seen else TelegramGift.objects.all()
    deactivated = missing.filter(telegram_present=True).update(
        telegram_present=False,
        is_available=False,
        updated_at=now,
    )
    return {"created": created, "updated": updated, "deactivated": int(deactivated), "seen": len(seen)}
