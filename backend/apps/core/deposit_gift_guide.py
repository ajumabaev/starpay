"""NFT deposit guide carousel — ordered MediaAsset frames on AppConfig."""

from __future__ import annotations

import logging
from typing import Any, TypedDict

from django.core.files.uploadedfile import UploadedFile
from django.db import IntegrityError

from .models import AppConfigSingleton, DepositGiftGuideFrame, MediaAsset, User

logger = logging.getLogger(__name__)


class DepositGuideFrameRow(TypedDict, total=False):
    frame_id: str
    media_id: str
    title: str
    file: UploadedFile | None
    removed: bool


def _local_file_missing(asset: MediaAsset) -> bool:
    """True when FileField name is set but bytes are gone from storage."""
    stored = getattr(asset, "file", None)
    name = getattr(stored, "name", None) if stored else None
    if not name:
        return False
    try:
        storage = stored.storage
        if hasattr(storage, "exists"):
            return not storage.exists(name)
    except Exception:  # noqa: BLE001
        return True
    return False


def _media_file_missing(asset: MediaAsset) -> bool:
    """True when the asset has no usable URL (local file gone and no external_url)."""
    external = (asset.external_url or "").strip()
    stored = getattr(asset, "file", None)
    name = getattr(stored, "name", None) if stored else None
    if not name:
        # External-only assets are fine; completely empty rows are missing.
        return not bool(external)
    if _local_file_missing(asset):
        # Prefer CDN/external if local volume file vanished after deploy.
        return not bool(external)
    return False


def _media_public_url(asset: MediaAsset) -> str:
    """Working public URL: CDN when in R2, /media when on disk, else external_url."""
    stored = getattr(asset, "file", None)
    name = (getattr(stored, "name", None) or "").strip() if stored else ""
    if name:
        from django.conf import settings

        from config.storage_backends import public_object_in_r2, stored_media_public_url

        if getattr(settings, "USE_R2_MEDIA", False) and public_object_in_r2(name):
            pub = stored_media_public_url(name)
            if pub:
                return pub
        if not _local_file_missing(asset):
            pub = stored_media_public_url(name)
            if pub:
                return pub
            try:
                return (stored.url or "").strip()
            except ValueError:
                pass
    return (asset.external_url or "").strip()


def _apply_upload_to_asset(
    asset: MediaAsset,
    *,
    upload: UploadedFile,
    title: str,
    uploaded_by: User | None,
) -> MediaAsset:
    label = (title or upload.name or asset.title or "")[:128]
    asset.file = upload
    if label:
        asset.title = label
    if uploaded_by is not None:
        asset.uploaded_by = uploaded_by
    # Force full metadata recompute for the new bytes.
    asset.sha256 = ""
    asset.size_bytes = 0
    asset.compute_metadata()
    asset.save(skip_metadata=True)
    return asset


def _media_from_upload(*, upload: UploadedFile, title: str, uploaded_by: User | None) -> MediaAsset:
    """Store upload as MediaAsset.

    Same sha256 + healthy file → reuse (dedupe).
    Same sha256 + missing file on disk → rewrite bytes onto that row (fixes vanished
    media volume files without UniqueViolation).
    """
    label = (title or upload.name or "")[:128]
    probe = MediaAsset(title=label, uploaded_by=uploaded_by)
    probe.file = upload
    probe.compute_metadata()

    if probe.sha256:
        existing = MediaAsset.objects.filter(sha256=probe.sha256).first()
        if existing is not None:
            if _media_file_missing(existing):
                logger.warning(
                    "deposit_guide_restore_missing_media media_id=%s name=%s",
                    existing.pk,
                    getattr(existing.file, "name", ""),
                )
                # Rewind upload after probe hashed it.
                try:
                    upload.seek(0)
                except (AttributeError, OSError):
                    pass
                return _apply_upload_to_asset(
                    existing, upload=upload, title=label, uploaded_by=uploaded_by
                )
            if label and existing.title != label:
                existing.title = label
                existing.save(update_fields=["title", "updated_at"])
            return existing

    asset = MediaAsset(title=label, uploaded_by=uploaded_by)
    asset.file = upload
    asset.sha256 = probe.sha256
    asset.size_bytes = probe.size_bytes
    asset.mime_type = probe.mime_type
    asset.kind = probe.kind
    asset.width = probe.width
    asset.height = probe.height
    asset.is_validated = probe.is_validated
    try:
        # Rewind after probe read so FileField can store the bytes.
        try:
            upload.seek(0)
        except (AttributeError, OSError):
            pass
        asset.save(skip_metadata=True)
    except IntegrityError:
        if not probe.sha256:
            raise
        existing = MediaAsset.objects.filter(sha256=probe.sha256).first()
        if existing is None:
            raise
        if _media_file_missing(existing):
            try:
                upload.seek(0)
            except (AttributeError, OSError):
                pass
            return _apply_upload_to_asset(
                existing, upload=upload, title=label, uploaded_by=uploaded_by
            )
        return existing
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
    """Rows for admin widget + API.

    Missing storage files stay visible in admin (empty preview + file_missing) so
    re-upload is possible; callers that need working URLs must filter file_missing.
    """
    frames = (
        DepositGiftGuideFrame.objects.filter(app_config=app_config)
        .select_related("media")
        .order_by("sort_order", "pk")
    )
    out: list[dict[str, Any]] = []
    for frame in frames:
        if not frame.media_id or not frame.media:
            continue
        media = frame.media
        local_gone = _local_file_missing(media)
        missing = _media_file_missing(media)
        url = _media_public_url(media)
        if local_gone:
            logger.warning(
                "deposit_guide_media_missing media_id=%s name=%s has_external=%s",
                frame.media_id,
                getattr(media.file, "name", ""),
                bool((media.external_url or "").strip()),
            )
        if not url and not missing:
            continue
        out.append(
            {
                "frame_id": str(frame.pk),
                "media_id": str(frame.media_id),
                "title": media.title if frame.media_id else "",
                "url": url,
                "file_missing": missing,
            }
        )
    return out
