"""Persist gift sticker/thumb bytes into MediaAsset + GiftMediaRevision."""

from __future__ import annotations

import hashlib
import logging
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Any

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import GiftMediaRevision, MediaAsset, MediaKind, TelegramGift

logger = logging.getLogger(__name__)

# Telegram thumbs for animated stickers are ~128px; detail UI needs a sharp raster.
HQ_PREVIEW_SIZE = 512
HQ_PREVIEW_MIN_EDGE = 400


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest_fallback(content: bytes) -> str:
    return _sha256(content)[:32]


def render_tgs_preview_webp(tgs_bytes: bytes, *, size: int = HQ_PREVIEW_SIZE) -> bytes | None:
    """Rasterize frame 0 of a TGS sticker to a high-res WebP (RGBA)."""
    if not tgs_bytes:
        return None
    try:
        from rlottie_python import LottieAnimation
    except Exception:  # noqa: BLE001
        logger.warning("rlottie_python_unavailable")
        return None
    path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".tgs", delete=False) as tmp:
            tmp.write(tgs_bytes)
            path = Path(tmp.name)
        anim = LottieAnimation.from_tgs(path=str(path))
        frame = anim.render_pillow_frame(frame_num=0, width=size, height=size)
        if frame.mode not in ("RGBA", "RGB"):
            frame = frame.convert("RGBA")
        out = BytesIO()
        frame.save(out, format="WEBP", quality=92, method=6)
        return out.getvalue()
    except Exception:  # noqa: BLE001
        logger.exception("tgs_preview_render_failed")
        return None
    finally:
        if path is not None:
            try:
                path.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass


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


def _preview_needs_upgrade(preview: MediaAsset | None) -> bool:
    if preview is None:
        return True
    w = int(preview.width or 0)
    h = int(preview.height or 0)
    if w <= 0 or h <= 0:
        return True
    return min(w, h) < HQ_PREVIEW_MIN_EDGE


def ensure_hq_preview(rev: GiftMediaRevision) -> bool:
    """Upgrade animated-gift preview from TGS when only a tiny Telegram thumb exists."""
    animated = rev.animated
    if not animated or not animated.file:
        return False
    if not _preview_needs_upgrade(rev.preview):
        return False
    try:
        tgs_bytes = bytes(animated.file.read())
    except Exception:  # noqa: BLE001
        logger.exception("gift_tgs_read_failed revision=%s", rev.pk)
        return False
    if animated.file:
        try:
            animated.file.close()
        except Exception:  # noqa: BLE001
            pass
    rendered = render_tgs_preview_webp(tgs_bytes)
    if not rendered:
        return False
    gift_id = ""
    try:
        gift_id = str(rev.gift.gift_id)
    except Exception:  # noqa: BLE001
        gift_id = str(rev.pk)
    preview_asset = _store_bytes(
        content=rendered,
        filename=f"gift_{gift_id}_preview.webp",
        mime="image/webp",
        title=f"Gift {gift_id} preview",
    )
    if rev.preview_id == preview_asset.id:
        return False
    rev.preview = preview_asset
    rev.save(update_fields=["preview"])
    return True


def ensure_media_revision(gift: TelegramGift, row: dict[str, Any]) -> GiftMediaRevision | None:
    """Create a new revision when sticker file_unique_id changed; else keep current."""
    media = row.get("media") or {}
    sticker = media.get("sticker") or {}
    file_unique = str(row.get("file_unique_id") or sticker.get("file_unique_id") or "").strip()
    current = gift.media_revision
    if current and file_unique and current.telegram_file_unique_id == file_unique:
        try:
            ensure_hq_preview(current)
        except Exception:  # noqa: BLE001
            logger.exception("gift_hq_preview_upgrade_failed gift_id=%s", gift.gift_id)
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
        rendered = render_tgs_preview_webp(content)
        if rendered:
            preview_asset = _store_bytes(
                content=rendered,
                filename=f"gift_{gift.gift_id}_preview.webp",
                mime="image/webp",
                title=f"Gift {gift.gift_id} preview",
            )
        else:
            # Fallback: tiny Telegram thumb (FE prefers Lottie when available).
            preview_asset = thumb_asset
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


def warm_gift_media_storage(
    *,
    limit: int = 50,
    kinds: tuple[str, ...] = ("preview", "thumb", "animated"),
    only_missing: bool = True,
    animated_only: bool = False,
) -> dict[str, int]:
    """Download gift bytes via Telethon proxy path and persist to MediaAsset (R2 when enabled)."""
    from .gift_media_proxy import download_gift_media

    kind_list = [k.strip().lower() for k in kinds if k.strip().lower() in {"preview", "thumb", "animated"}]
    if not kind_list:
        kind_list = ["preview", "thumb", "animated"]

    qs = TelegramGift.objects.filter(telegram_present=True).order_by("gift_id")
    if animated_only:
        qs = qs.filter(is_animated=True)
    if only_missing:
        qs = qs.filter(media_revision__isnull=True)
    gifts = list(qs[: max(1, int(limit or 50))])

    ok = 0
    failed = 0
    for gift in gifts:
        for kind in kind_list:
            if kind == "animated" and not gift.is_animated:
                continue
            try:
                download_gift_media(str(gift.gift_id), kind=kind)
                ok += 1
            except Exception:  # noqa: BLE001
                failed += 1
                logger.debug(
                    "warm_gift_media_failed gift_id=%s kind=%s",
                    gift.gift_id,
                    kind,
                    exc_info=True,
                )
    return {"ok": ok, "failed": failed, "gifts_scanned": len(gifts)}


def backfill_hq_previews(*, limit: int = 0) -> dict[str, int]:
    """Re-render low-res animated previews from stored TGS files."""
    qs = (
        GiftMediaRevision.objects.filter(animated__isnull=False)
        .filter(Q(preview__isnull=True) | Q(preview__width__lt=HQ_PREVIEW_MIN_EDGE) | Q(preview__height__lt=HQ_PREVIEW_MIN_EDGE))
        .select_related("preview", "animated", "gift")
        .order_by("id")
    )
    if limit > 0:
        qs = qs[:limit]
    upgraded = 0
    failed = 0
    for rev in qs:
        try:
            if ensure_hq_preview(rev):
                upgraded += 1
            else:
                failed += 1
        except Exception:  # noqa: BLE001
            failed += 1
            logger.exception("gift_hq_preview_backfill_failed revision=%s", rev.pk)
    return {"upgraded": upgraded, "failed": failed}


def persist_proxy_download_bytes(
    gift: TelegramGift,
    *,
    kind: str,
    content: bytes,
    content_type: str,
) -> bool:
    """Save proxy/Telethon bytes into MediaAsset (+ R2) and attach to gift.media_revision."""
    raw = bytes(content or b"")
    if not raw or len(raw) > 8 * 1024 * 1024:
        return False
    slot = (kind or "preview").strip().lower()
    if slot not in {"preview", "thumb", "animated"}:
        return False

    gift_id = str(gift.gift_id or "").strip()
    if not gift_id:
        return False

    mime = (content_type or "").strip().lower()
    if slot == "animated":
        filename = f"gift_{gift_id}.tgs"
        if "webm" in mime:
            filename = f"gift_{gift_id}.webm"
            mime = mime or "video/webm"
        else:
            mime = mime or "application/x-tgsticker"
        title = f"Gift {gift_id} animated"
    elif slot == "thumb":
        filename = f"gift_{gift_id}_thumb.webp"
        mime = mime or "image/webp"
        title = f"Gift {gift_id} thumb"
    else:
        filename = f"gift_{gift_id}_preview.webp"
        mime = mime or "image/webp"
        title = f"Gift {gift_id} preview"

    asset = _store_bytes(content=raw, filename=filename, mime=mime, title=title)
    field = {"preview": "preview", "thumb": "thumb", "animated": "animated"}[slot]

    with transaction.atomic():
        # Lock only TelegramGift — select_related(media_revision) + FOR UPDATE breaks on PG
        # when media_revision_id is null (outer join).
        locked = TelegramGift.objects.select_for_update().filter(pk=gift.pk).first()
        if not locked:
            return False
        rev = None
        if locked.media_revision_id:
            rev = (
                GiftMediaRevision.objects.select_for_update()
                .filter(pk=locked.media_revision_id)
                .first()
            )
        if rev is None:
            create_kwargs: dict[str, Any] = {
                "gift": locked,
                field: asset,
                "telegram_file_unique_id": digest_fallback(raw),
            }
            rev = GiftMediaRevision.objects.create(**create_kwargs)
            locked.media_revision = rev
            locked.save(update_fields=["media_revision", "updated_at"])
            return True
        current = getattr(rev, field, None)
        if current and (current.sha256 or "") == asset.sha256:
            return False
        setattr(rev, field, asset)
        rev.save(update_fields=[field])
    return True


def persist_gift_catalog(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Upsert unlimited gifts. Never overwrite admin titles. Never hard-delete.

    Media binaries are not stored — FE/admin use Telegram-backed proxy URLs.
    """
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
        sticker_ref = row.get("sticker_ref") if isinstance(row.get("sticker_ref"), dict) else {}
        gift, was_created = TelegramGift.objects.get_or_create(
            gift_id=gift_id,
            defaults={
                "star_count": star_count,
                "is_animated": is_animated,
                "is_available": False,
                "telegram_present": True,
                "synced_at": now,
                "sticker_ref": sticker_ref or {},
            },
        )
        if was_created:
            created += 1
        else:
            gift.star_count = star_count
            gift.is_animated = is_animated
            gift.telegram_present = True
            gift.synced_at = now
            if sticker_ref:
                gift.sticker_ref = sticker_ref
            gift.save(
                update_fields=[
                    "star_count",
                    "is_animated",
                    "telegram_present",
                    "synced_at",
                    "sticker_ref",
                    "updated_at",
                ]
            )
            updated += 1
        # Do not download / persist MediaAsset revisions on sync.

    missing = TelegramGift.objects.exclude(gift_id__in=seen) if seen else TelegramGift.objects.all()
    deactivated = missing.filter(telegram_present=True).update(
        telegram_present=False,
        is_available=False,
        updated_at=now,
    )
    return {"created": created, "updated": updated, "deactivated": int(deactivated), "seen": len(seen)}
