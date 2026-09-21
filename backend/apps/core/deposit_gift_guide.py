"""NFT deposit guide carousel — ordered MediaAsset frames on AppConfig."""

from __future__ import annotations

import logging
from typing import Any, TypedDict

from django.core.files.uploadedfile import UploadedFile

from .models import AppConfigSingleton, DepositGiftGuideFrame, MediaAsset, User

logger = logging.getLogger(__name__)


class DepositGuideFrameRow(TypedDict, total=False):
    frame_id: str
    media_id: str
    title: str
    file: UploadedFile | None
    removed: bool


def _media_from_upload(*, upload: UploadedFile, title: str, uploaded_by: User | None) -> MediaAsset:
    asset = MediaAsset(title=(title or upload.name or "")[:128], uploaded_by=uploaded_by)
    asset.file = upload
    asset.save()
    duplicate = asset.find_duplicate()
    if duplicate and duplicate.pk != asset.pk:
        asset.delete()
        asset = duplicate
        if title and asset.title != title:
            asset.title = title[:128]
            asset.save(update_fields=["title", "updated_at"])
    return asset


def _resolve_media_for_row(
    row: DepositGuideFrameRow,
    *,
    uploaded_by: User | None,
) -> MediaAsset | None:
    upload = row.get("file")
    title = (row.get("title") or "").strip()
    media_id = (row.get("media_id") or "").strip()

    if upload:
        return _media_from_upload(upload=upload, title=title, uploaded_by=uploaded_by)

    if not media_id:
        return None

    asset = MediaAsset.objects.filter(pk=media_id).first()
    if not asset:
        return None
    if title and asset.title != title:
        asset.title = title[:128]
        asset.save(update_fields=["title", "updated_at"])
    return asset


def sync_deposit_gift_guide_frames(
    app_config: AppConfigSingleton,
    rows: list[DepositGuideFrameRow] | None,
    *,
    uploaded_by: User | None = None,
) -> None:
    """Replace ordered guide frames from admin widget rows."""
    existing = {
        str(frame.pk): frame
        for frame in DepositGiftGuideFrame.objects.filter(app_config=app_config).select_related("media")
    }
    kept_ids: set[str] = set()
    sort_order = 0

    for row in rows or []:
        if row.get("removed"):
            continue
        media = _resolve_media_for_row(row, uploaded_by=uploaded_by)
        if media is None:
            continue

        frame_id = (row.get("frame_id") or "").strip()
        frame = existing.get(frame_id) if frame_id else None
        if frame is not None:
            frame.media = media
            frame.sort_order = sort_order
            frame.save(update_fields=["media", "sort_order", "updated_at"])
        else:
            frame = DepositGiftGuideFrame.objects.create(
                app_config=app_config,
                media=media,
                sort_order=sort_order,
            )
        kept_ids.add(str(frame.pk))
        sort_order += 1

    for frame_id, frame in existing.items():
        if frame_id not in kept_ids:
            frame.delete()


def deposit_gift_guide_frame_rows(app_config: AppConfigSingleton) -> list[dict[str, Any]]:
    frames = (
        DepositGiftGuideFrame.objects.filter(app_config=app_config)
        .select_related("media")
        .order_by("sort_order", "pk")
    )
    out: list[dict[str, Any]] = []
    for frame in frames:
        if not frame.media_id or not frame.media:
            continue
        url = (frame.media.url or "").strip()
        if not url:
            continue
        # Skip DB rows whose file vanished from the media volume (broken /media URL).
        stored = getattr(frame.media, "file", None)
        if stored and getattr(stored, "name", None):
            try:
                storage = stored.storage
                if hasattr(storage, "exists") and not storage.exists(stored.name):
                    logger.warning(
                        "deposit_guide_media_missing media_id=%s name=%s",
                        frame.media_id,
                        stored.name,
                    )
                    continue
            except Exception:  # noqa: BLE001
                pass
        out.append(
            {
                "frame_id": str(frame.pk),
                "media_id": str(frame.media_id),
                "title": frame.media.title if frame.media_id else "",
                "url": url,
            }
        )
    return out
