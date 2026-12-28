"""Mobile shop announcement carousel — ordered MediaAsset frames on AppConfig."""

from __future__ import annotations

import logging
from typing import Any, Literal, TypedDict
from urllib.parse import urlparse

from django.core.files.uploadedfile import UploadedFile
from django.db import IntegrityError

from .deposit_gift_guide import _media_file_missing, _media_public_url
from .models import AppConfigSingleton, MediaAsset, ShopAnnouncementFrame, User
from .shop_announcement_media import (
    MAX_ANNOUNCEMENT_WIDTH,
    MOBILE_ANNOUNCEMENT_WIDTH,
    PreparedAnnouncementBundle,
    announcement_mobile_storage_name,
    prepare_shop_announcement_upload,
)

logger = logging.getLogger(__name__)

SHOP_ANNOUNCEMENT_LOCALES = ("en", "ru", "uz")
DEFAULT_SHOP_ANNOUNCEMENT_LOCALE = "en"
SHOP_ANNOUNCEMENT_APPEARANCES = ("light", "dark")
LOCALE_ALL = "all"
APPEARANCE_ANY = "any"

AnnouncementHrefKind = Literal["external", "internal"]

SHOP_ANNOUNCEMENT_INTERNAL_PREFIXES = (
    "/shop",
    "/balance",
    "/gifts",
    "/inventory",
    "/nfts",
    "/orders",
    "/premium",
    "/profile",
    "/rating",
    "/referral",
    "/rewards",
    "/stars",
    "/subscriptions",
    "/tasks",
)

SHOP_ANNOUNCEMENTS_PUBLIC_CACHE_KEY = "api:shop_announcements:items:v6"
SHOP_ANNOUNCEMENTS_PUBLIC_CACHE_TTL = 120
SHOP_ANNOUNCEMENTS_DEFAULT_PAGE_SIZE = 6
SHOP_ANNOUNCEMENTS_MAX_PAGE_SIZE = 12


def normalize_shop_announcement_locale(raw: str | None) -> str:
    code = (raw or "").strip().lower()[:2]
    if code in SHOP_ANNOUNCEMENT_LOCALES:
        return code
    return DEFAULT_SHOP_ANNOUNCEMENT_LOCALE


def normalize_shop_announcement_appearance(raw: str | None) -> str:
    code = (raw or "").strip().lower()
    if code in SHOP_ANNOUNCEMENT_APPEARANCES:
        return code
    return "light"


def _cache_key_for_locale(locale: str, appearance: str) -> str:
    loc = normalize_shop_announcement_locale(locale)
    app = normalize_shop_announcement_appearance(appearance)
    return f"{SHOP_ANNOUNCEMENTS_PUBLIC_CACHE_KEY}:{loc}:{app}"


def invalidate_shop_announcements_public_cache() -> None:
    from django.core.cache import cache

    try:
        for loc in SHOP_ANNOUNCEMENT_LOCALES:
            for app in SHOP_ANNOUNCEMENT_APPEARANCES:
                cache.delete(_cache_key_for_locale(loc, app))
    except Exception:  # noqa: BLE001
        pass


def _strip_locale_from_internal_path(path: str) -> str:
    if path == "/":
        return path
    segments = [s for s in path.split("/") if s != ""]
    if segments and segments[0] in SHOP_ANNOUNCEMENT_LOCALES:
        rest = "/" + "/".join(segments[1:]) if len(segments) > 1 else "/"
        return rest
    return path if path.startswith("/") else f"/{path}"


def _validate_internal_announcement_path(path: str) -> str:
    if not path.startswith("/") or path.startswith("//"):
        raise ValueError("invalid_href")
    if ".." in path:
        raise ValueError("invalid_href")
    if path.startswith("/api/") or path == "/api":
        raise ValueError("invalid_href")
    base = path.split("?", 1)[0].split("#", 1)[0]
    canonical = _strip_locale_from_internal_path(base)
    if canonical != "/" and not any(
        canonical == prefix or canonical.startswith(prefix + "/")
        for prefix in SHOP_ANNOUNCEMENT_INTERNAL_PREFIXES
    ):
        raise ValueError("invalid_href")
    return path


def announcement_href_kind(value: str) -> AnnouncementHrefKind:
    raw = (value or "").strip()
    if raw.startswith("/") and not raw.startswith("//"):
        return "internal"
    return "external"


def normalize_announcement_href(value: str) -> str:
    raw = (value or "").strip()
    if not raw or len(raw) > 512:
        raise ValueError("invalid_href")
    if announcement_href_kind(raw) == "internal":
        _validate_internal_announcement_path(raw)
        base = raw.split("?", 1)[0].split("#", 1)[0]
        tail = raw[len(base) :]
        canonical = _strip_locale_from_internal_path(base)
        return f"{canonical}{tail}"
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("invalid_href")
    if parsed.username or parsed.password:
        raise ValueError("invalid_href")
    return raw


def _variant_locale_key(frame: ShopAnnouncementFrame, locale: str) -> str:
    if frame.same_image_all_locales:
        return LOCALE_ALL
    return normalize_shop_announcement_locale(locale)


def _variant_appearance_key(frame: ShopAnnouncementFrame, appearance: str) -> str:
    if frame.same_image_all_themes:
        return APPEARANCE_ANY
    return normalize_shop_announcement_appearance(appearance)


def _lookup_variant_media(
    frame: ShopAnnouncementFrame,
    *,
    locale: str,
    appearance: str,
) -> MediaAsset | None:
    if not hasattr(frame, "media_variants"):
        return None
    loc = _variant_locale_key(frame, locale)
    app = _variant_appearance_key(frame, appearance)
    variants = list(frame.media_variants.all())
    for row in variants:
        if row.locale == loc and row.appearance == app and row.media_id:
            return row.media
    if app != APPEARANCE_ANY:
        for row in variants:
            if row.locale == loc and row.appearance == APPEARANCE_ANY and row.media_id:
                return row.media
    if loc != LOCALE_ALL:
        for row in variants:
            if row.locale == LOCALE_ALL and row.appearance == app and row.media_id:
                return row.media
        if app != APPEARANCE_ANY:
            for row in variants:
                if row.locale == LOCALE_ALL and row.appearance == APPEARANCE_ANY and row.media_id:
                    return row.media
        for fallback in (DEFAULT_SHOP_ANNOUNCEMENT_LOCALE, *SHOP_ANNOUNCEMENT_LOCALES):
            if fallback == loc:
                continue
            for row in variants:
                if row.locale == fallback and row.appearance == app and row.media_id:
                    return row.media
            if app != APPEARANCE_ANY:
                for row in variants:
                    if row.locale == fallback and row.appearance == APPEARANCE_ANY and row.media_id:
                        return row.media
    return None


def resolve_frame_media(
    frame: ShopAnnouncementFrame,
    locale: str,
    appearance: str = "light",
) -> MediaAsset | None:
    media = _lookup_variant_media(frame, locale=locale, appearance=appearance)
    if media is not None:
        return media
    if frame.same_image_all_locales and frame.same_image_all_themes:
        return frame.media if frame.media_id else None
    return frame.media if frame.media_id else None


def _remember_library_object(asset: MediaAsset) -> None:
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


def _persist_announcement_mobile_file(asset: MediaAsset, mobile: UploadedFile) -> None:
    from django.core.files.base import ContentFile

    main_name = (getattr(asset.file, "name", None) or "").strip()
    if not main_name or not mobile:
        return
    mobile_name = announcement_mobile_storage_name(main_name)
    try:
        mobile.seek(0)
        data = mobile.read()
    except (AttributeError, OSError, ValueError):
        return
    if not data:
        return
    storage = asset.file.storage
    try:
        if storage.exists(mobile_name):
            storage.delete(mobile_name)
        storage.save(mobile_name, ContentFile(data))
    except Exception:  # noqa: BLE001
        logger.exception("shop_announcement_mobile_save_failed media_id=%s", asset.pk)
        return
    meta = dict(asset.metadata or {})
    meta["announcement_mobile"] = mobile_name
    asset.metadata = meta
    asset.save(update_fields=["metadata", "updated_at"])


def announcement_public_urls(media: MediaAsset) -> tuple[str, str]:
    """Return (display_url, mobile_url) for carousel srcSet."""
    display = _media_public_url(media)
    mobile = display
    meta = media.metadata if isinstance(media.metadata, dict) else {}
    mobile_name = str(meta.get("announcement_mobile") or "").strip()
    if mobile_name:
        from config.storage_backends import stored_media_public_url

        pub = stored_media_public_url(mobile_name)
        if pub:
            mobile = pub
        elif not _media_file_missing(media):
            try:
                if media.file.storage.exists(mobile_name):
                    mobile = stored_media_public_url(mobile_name) or display
            except Exception:  # noqa: BLE001
                pass
    return display, mobile


def _apply_upload_to_asset(
    asset: MediaAsset,
    *,
    upload: UploadedFile,
    title: str,
    uploaded_by: User | None,
    mobile_upload: UploadedFile | None = None,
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
    if mobile_upload is not None:
        _persist_announcement_mobile_file(asset, mobile_upload)
    return asset


def _prepare_bundle(upload: UploadedFile) -> PreparedAnnouncementBundle:
    return prepare_shop_announcement_upload(upload)


def _media_from_upload(*, upload: UploadedFile, title: str, uploaded_by: User | None) -> MediaAsset:
    bundle = _prepare_bundle(upload)
    upload = bundle.display
    mobile_upload = bundle.mobile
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
                    mobile_upload.seek(0)
                except (AttributeError, OSError):
                    pass
                bundle = _prepare_bundle(upload)
                return _apply_upload_to_asset(
                    existing,
                    upload=bundle.display,
                    title=label,
                    uploaded_by=uploaded_by,
                    mobile_upload=bundle.mobile,
                )
            if label and existing.title != label:
                existing.title = label
                existing.save(update_fields=["title", "updated_at"])
            if not (existing.metadata or {}).get("announcement_mobile"):
                _persist_announcement_mobile_file(existing, mobile_upload)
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
        _persist_announcement_mobile_file(asset, mobile_upload)
    except IntegrityError:
        if not probe.sha256:
            raise
        existing = MediaAsset.objects.filter(sha256=probe.sha256).first()
        if existing is None:
            raise
        if _media_file_missing(existing):
            bundle = _prepare_bundle(upload)
            return _apply_upload_to_asset(
                existing,
                upload=bundle.display,
                title=label,
                uploaded_by=uploaded_by,
                mobile_upload=bundle.mobile,
            )
        return existing
    return asset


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


def _public_url_for_frame_media(
    frame: ShopAnnouncementFrame,
    locale: str,
    appearance: str,
) -> tuple[str, bool]:
    media = resolve_frame_media(frame, locale, appearance)
    if not media:
        return "", True
    local_gone = _local_file_missing(media)
    missing = _media_file_missing(media)
    url = _media_public_url(media)
    if local_gone:
        logger.warning(
            "shop_announcement_media_missing media_id=%s name=%s has_external=%s",
            media.pk,
            getattr(media.file, "name", ""),
            bool((media.external_url or "").strip()),
        )
    return url, missing


def shop_announcement_frame_rows(
    app_config: AppConfigSingleton,
    *,
    locale: str = DEFAULT_SHOP_ANNOUNCEMENT_LOCALE,
) -> list[dict[str, Any]]:
    frames = (
        ShopAnnouncementFrame.objects.filter(app_config=app_config)
        .select_related("media")
        .prefetch_related("media_variants__media")
        .order_by("sort_order", "pk")
    )
    out: list[dict[str, Any]] = []
    for frame in frames:
        url_light, missing_light = _public_url_for_frame_media(frame, locale, "light")
        url_dark, missing_dark = _public_url_for_frame_media(frame, locale, "dark")
        missing = missing_light and missing_dark
        if not url_light and not url_dark and missing:
            continue
        primary = url_light or url_dark
        if not primary:
            continue
        out.append(
            {
                "frame_id": str(frame.pk),
                "media_id": str(frame.media_id or ""),
                "href": frame.href or "",
                "url": primary,
                "url_light": url_light or url_dark,
                "url_dark": url_dark or url_light,
                "file_missing": missing,
            }
        )
    return out


def _safe_href_for_api(raw: str) -> str:
    try:
        return normalize_announcement_href(raw)
    except ValueError:
        return ""


def shop_announcement_api_items(
    app_config: AppConfigSingleton | None = None,
    *,
    locale: str = DEFAULT_SHOP_ANNOUNCEMENT_LOCALE,
    appearance: str = "light",
) -> list[dict[str, str]]:
    """Resolved slides — mobile WebP ``image_url`` + optional ``image_srcset`` (like gift catalog)."""
    from .services import get_or_create_app_config

    cfg = app_config or get_or_create_app_config()
    app = normalize_shop_announcement_appearance(appearance)
    loc = normalize_shop_announcement_locale(locale)
    items: list[dict[str, str]] = []
    frames = (
        ShopAnnouncementFrame.objects.filter(app_config=cfg)
        .select_related("media")
        .prefetch_related("media_variants__media")
        .order_by("sort_order", "pk")
    )
    for frame in frames:
        if not frame.is_active:
            continue
        media = resolve_frame_media(frame, loc, app)
        if not media or _media_file_missing(media):
            continue
        href = _safe_href_for_api(frame.href or "")
        if not href:
            continue
        display_url, mobile_url = announcement_public_urls(media)
        display_url = _safe_public_http_url(display_url)
        mobile_url = _safe_public_http_url(mobile_url)
        if not display_url and not mobile_url:
            continue
        image_url = mobile_url or display_url
        srcset = ""
        if mobile_url and display_url and mobile_url != display_url:
            srcset = (
                f"{mobile_url} {MOBILE_ANNOUNCEMENT_WIDTH}w, "
                f"{display_url} {MAX_ANNOUNCEMENT_WIDTH}w"
            )
        items.append(
            {
                "id": str(frame.pk),
                "href": href,
                "href_type": announcement_href_kind(href),
                "image_url": image_url,
                "image_srcset": srcset,
            }
        )
    return items


def cached_shop_announcement_api_items(
    locale: str = DEFAULT_SHOP_ANNOUNCEMENT_LOCALE,
    *,
    appearance: str = "light",
) -> list[dict[str, str]]:
    from django.core.cache import cache

    key = _cache_key_for_locale(locale, appearance)
    cached = cache.get(key)
    if isinstance(cached, list):
        return cached
    items = shop_announcement_api_items(locale=locale, appearance=appearance)
    try:
        cache.set(key, items, SHOP_ANNOUNCEMENTS_PUBLIC_CACHE_TTL)
    except Exception:  # noqa: BLE001
        pass
    return items


def paginate_shop_announcement_items(
    items: list[dict[str, str]],
    *,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    page = max(int(page or 1), 1)
    page_size = max(min(int(page_size or SHOP_ANNOUNCEMENTS_DEFAULT_PAGE_SIZE), SHOP_ANNOUNCEMENTS_MAX_PAGE_SIZE), 1)
    total = len(items)
    start = (page - 1) * page_size
    chunk = items[start : start + page_size]
    return {
        "items": chunk,
        "page": page,
        "page_size": page_size,
        "total": total,
        "has_more": start + len(chunk) < total,
    }


def shop_announcement_upload_field_names(
    *,
    same_locales: bool,
    same_themes: bool,
) -> list[str]:
    """Admin form image field names required for the toggles."""
    if same_locales and same_themes:
        return ["image"]
    if same_locales and not same_themes:
        return ["image_light", "image_dark"]
    if not same_locales and same_themes:
        return [f"image_{loc}" for loc in SHOP_ANNOUNCEMENT_LOCALES]
    names: list[str] = []
    for loc in SHOP_ANNOUNCEMENT_LOCALES:
        names.extend(f"image_{loc}_{app}" for app in SHOP_ANNOUNCEMENT_APPEARANCES)
    return names


def shop_announcement_all_upload_field_names() -> list[str]:
    """Every admin upload slot (union of locale/theme toggle modes)."""
    out: list[str] = []
    seen: set[str] = set()
    for same_locales in (True, False):
        for same_themes in (True, False):
            for name in shop_announcement_upload_field_names(
                same_locales=same_locales,
                same_themes=same_themes,
            ):
                if name not in seen:
                    seen.add(name)
                    out.append(name)
    return out


def shop_announcement_variant_key_for_field(field_name: str) -> tuple[str, str] | None:
    if field_name == "image":
        return LOCALE_ALL, APPEARANCE_ANY
    if field_name == "image_light":
        return LOCALE_ALL, "light"
    if field_name == "image_dark":
        return LOCALE_ALL, "dark"
    if field_name.startswith("image_") and field_name.count("_") == 1:
        loc = field_name.removeprefix("image_")
        if loc in SHOP_ANNOUNCEMENT_LOCALES:
            return loc, APPEARANCE_ANY
    if field_name.startswith("image_") and field_name.count("_") == 2:
        _, loc, app = field_name.split("_", 2)
        if loc in SHOP_ANNOUNCEMENT_LOCALES and app in SHOP_ANNOUNCEMENT_APPEARANCES:
            return loc, app
    return None