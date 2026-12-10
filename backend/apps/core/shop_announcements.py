"""Mobile shop announcement carousel — ordered MediaAsset frames on AppConfig."""

from __future__ import annotations

import logging
from typing import Any, TypedDict
from urllib.parse import urlparse

from django.core.files.uploadedfile import UploadedFile
from django.db import IntegrityError

from .deposit_gift_guide import _media_file_missing, _media_public_url
from .models import AppConfigSingleton, MediaAsset, ShopAnnouncementFrame, User
from .shop_announcement_media import prepare_shop_announcement_upload

logger = logging.getLogger(__name__)

SHOP_ANNOUNCEMENTS_PUBLIC_CACHE_KEY = "api:shop_announcements:items:v1"
SHOP_ANNOUNCEMENTS_PUBLIC_CACHE_TTL = 120


def invalidate_shop_announcements_public_cache() -> None:
    from django.core.cache import cache

    try:
        cache.delete(SHOP_ANNOUNCEMENTS_PUBLIC_CACHE_KEY)
    except Exception:  # noqa: BLE001
        pass


def _remember_library_object(asset: MediaAsset) -> None:
    """CDN/R2 HEAD cache — same path as gift library uploads (GradualPublicStorage)."""
    stored = getattr(asset, "file", None)
    name = (getattr(stored, "name", None) or "").strip() if stored else ""
    if not name:
        return
    try:
        from config.storage_backends import remember_public_object

        remember_public_object(name, True)
    except Exception:  # noqa: BLE001
        pass


class ShopAnnouncementRow(TypedDict, total=False):
    frame_id: str
    media_id: str
    href: str
    file: UploadedFile | None
    removed: bool


def _local_file_missing(asset: MediaAsset) -> bool:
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
    meta = dict(asset.metadata or {})
    meta["source"] = "shop_announcement"
    asset.metadata = meta
    asset.sha256 = ""
    asset.size_bytes = 0
    asset.compute_metadata()
    asset.save(skip_metadata=True)
    _remember_library_object(asset)
    return asset


def _media_from_upload(*, upload: UploadedFile, title: str, uploaded_by: User | None) -> MediaAsset:
    upload = prepare_shop_announcement_upload(upload)
    label = (title or upload.name or "")[:128]
    probe = MediaAsset(title=label, uploaded_by=uploaded_by)
    probe.file = upload
    probe.compute_metadata()

    if probe.sha256:
        existing = MediaAsset.objects.filter(sha256=probe.sha256).first()
        if existing is not None:
            if _media_file_missing(existing):
                logger.warning(
                    "shop_announcement_restore_missing_media media_id=%s name=%s",
                    existing.pk,
                    getattr(existing.file, "name", ""),
                )
                try:
                    upload.seek(0)
                except (AttributeError, OSError):
                    pass
                upload = prepare_shop_announcement_upload(upload)
                return _apply_upload_to_asset(
                    existing, upload=upload, title=label, uploaded_by=uploaded_by
                )
            if label and existing.title != label:
                existing.title = label
                existing.save(update_fields=["title", "updated_at"])
            return existing

    asset = MediaAsset(
        title=label,
        uploaded_by=uploaded_by,
        metadata={"source": "shop_announcement"},
    )
    asset.file = upload
    asset.sha256 = probe.sha256
    asset.size_bytes = probe.size_bytes
    asset.mime_type = probe.mime_type
    asset.kind = probe.kind
    asset.width = probe.width
    asset.height = probe.height
    asset.is_validated = probe.is_validated
    try:
        try:
            upload.seek(0)
        except (AttributeError, OSError):
            pass
        asset.save(skip_metadata=True)
        _remember_library_object(asset)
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
            upload = prepare_shop_announcement_upload(upload)
            return _apply_upload_to_asset(
                existing, upload=upload, title=label, uploaded_by=uploaded_by
            )
        return existing
    return asset


def normalize_announcement_href(value: str) -> str:
    raw = (value or "").strip()
    if not raw or len(raw) > 512:
        raise ValueError("invalid_href")
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("invalid_href")
    if parsed.username or parsed.password:
        raise ValueError("invalid_href")
    return raw


def _safe_public_http_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw or len(raw) > 2048:
        return ""
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https") or not parsed.netloc:
        return ""
    return raw


def _resolve_media_for_row(
    row: ShopAnnouncementRow,
    *,
    uploaded_by: User | None,
) -> MediaAsset | None:
    upload = row.get("file")
    href = (row.get("href") or "").strip()
    media_id = (row.get("media_id") or "").strip()

    if upload:
        title = href[:128] if href else (upload.name or "Shop announcement")
        return _media_from_upload(upload=upload, title=title, uploaded_by=uploaded_by)

    if not media_id:
        return None

    asset = MediaAsset.objects.filter(pk=media_id).first()
    if not asset:
        return None
    if href:
        label = href[:128]
        if asset.title != label:
            asset.title = label
            asset.save(update_fields=["title", "updated_at"])
    return asset


def sync_shop_announcement_frames(
    app_config: AppConfigSingleton,
    rows: list[ShopAnnouncementRow] | None,
    *,
    uploaded_by: User | None = None,
) -> None:
    existing = {
        str(frame.pk): frame
        for frame in ShopAnnouncementFrame.objects.filter(app_config=app_config).select_related("media")
    }
    kept_ids: set[str] = set()
    sort_order = 0

    for row in rows or []:
        if row.get("removed"):
            continue
        href = (row.get("href") or "").strip()
        media = _resolve_media_for_row(row, uploaded_by=uploaded_by)
        if media is None or not href:
            continue
        try:
            href = normalize_announcement_href(href)
        except ValueError:
            continue

        frame_id = (row.get("frame_id") or "").strip()
        frame = existing.get(frame_id) if frame_id else None
        if frame is not None:
            frame.media = media
            frame.href = href
            frame.sort_order = sort_order
            frame.save(update_fields=["media", "href", "sort_order", "updated_at"])
        else:
            frame = ShopAnnouncementFrame.objects.create(
                app_config=app_config,
                media=media,
                href=href,
                sort_order=sort_order,
            )
        kept_ids.add(str(frame.pk))
        sort_order += 1

    for frame_id, frame in existing.items():
        if frame_id not in kept_ids:
            frame.delete()

    invalidate_shop_announcements_public_cache()


def shop_announcement_frame_rows(app_config: AppConfigSingleton) -> list[dict[str, Any]]:
    frames = (
        ShopAnnouncementFrame.objects.filter(app_config=app_config)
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
                "shop_announcement_media_missing media_id=%s name=%s has_external=%s",
                frame.media_id,
                getattr(media.file, "name", ""),
                bool((media.external_url or "").strip()),
            )
        if not url and missing:
            continue
        out.append(
            {
                "frame_id": str(frame.pk),
                "media_id": str(frame.media_id),
                "href": frame.href or "",
                "url": url,
                "file_missing": missing,
            }
        )
    return out


def shop_announcement_api_items(app_config: AppConfigSingleton | None = None) -> list[dict[str, str]]:
    from .services import get_or_create_app_config

    cfg = app_config or get_or_create_app_config()
    items: list[dict[str, str]] = []
    for row in shop_announcement_frame_rows(cfg):
        if row.get("file_missing"):
            continue
        url = _safe_public_http_url(row.get("url") or "")
        try:
            href = normalize_announcement_href(row.get("href") or "")
        except ValueError:
            continue
        frame_id = (row.get("frame_id") or "").strip()
        if not url or not href or not frame_id:
            continue
        items.append(
            {
                "id": frame_id,
                "href": href,
                "image_url": url,
            }
        )
    return items


def cached_shop_announcement_api_items() -> list[dict[str, str]]:
    from django.core.cache import cache

    cached = cache.get(SHOP_ANNOUNCEMENTS_PUBLIC_CACHE_KEY)
    if isinstance(cached, list):
        return cached
    items = shop_announcement_api_items()
    try:
        cache.set(SHOP_ANNOUNCEMENTS_PUBLIC_CACHE_KEY, items, SHOP_ANNOUNCEMENTS_PUBLIC_CACHE_TTL)
    except Exception:  # noqa: BLE001
        pass
    return items