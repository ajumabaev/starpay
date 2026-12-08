"""Persist Telegram profile photos for app users (revision-based sync)."""

from __future__ import annotations

import logging
from typing import Any, Mapping
from urllib.parse import urlparse

import httpx
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.utils import timezone

logger = logging.getLogger(__name__)

TG_API = "https://api.telegram.org"
_PHOTO_SYNC_SCHEDULE_PREFIX = "core:photo_sync_scheduled:v1:"
_PHOTO_SYNC_SCHEDULE_TTL = 300
_BYTES_CACHE_PREFIX = "core:user_avatar_bytes:v1:"
_BYTES_CACHE_TTL = 6 * 3600


def normalize_photo_revision(photo_url: str | None) -> str:
    """Stable fingerprint for a Telegram userpic URL (empty = no photo)."""
    raw = (photo_url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
        path = (parsed.path or "").strip("/")
    except Exception:  # noqa: BLE001
        path = raw
    if not path:
        return ""
    # t.me/i/userpic/320/<token>.svg — token is the changing part.
    parts = [p for p in path.split("/") if p]
    if not parts:
        return ""
    if "userpic" in parts:
        idx = parts.index("userpic")
        token_part = parts[idx + 2] if idx + 2 < len(parts) else parts[-1]
        token = token_part.split(".", 1)[0]
        return token[:128] if token else parts[-1][:128]
    return parts[-1][:128]


def _stored_photo_name(user) -> str:
    photo = getattr(user, "profile_photo", None)
    if not photo:
        return ""
    return (getattr(photo, "name", None) or str(photo) or "").strip()


def _has_stored_photo(user) -> bool:
    return bool(_stored_photo_name(user))


def user_avatar_api_path(user) -> str | None:
    """Public avatar URL — CDN when on R2, else same-origin API (streams disk/R2)."""
    tid = getattr(user, "telegram_id", None)
    rev = (getattr(user, "telegram_photo_revision", None) or "").strip()
    base = f"/api/users/{int(user.id)}/avatar"
    query = f"?v={rev}" if rev else ("?v=stored" if _has_stored_photo(user) else "")

    if not tid and not _has_stored_photo(user) and not rev:
        return None

    photo_name = _stored_photo_name(user)
    if photo_name:
        try:
            from django.conf import settings
            from django.core.files.storage import default_storage

            if default_storage.exists(photo_name):
                from config.storage_backends import public_object_in_r2, stored_media_public_url

                if getattr(settings, "USE_R2_MEDIA", False) and public_object_in_r2(photo_name):
                    cdn = stored_media_public_url(photo_name)
                    if cdn and cdn.startswith("https://"):
                        suffix = f"?v={rev}" if rev else "?v=stored"
                        return f"{cdn}{suffix}"
                return f"{base}{query}" if query else base
        except Exception:  # noqa: BLE001
            logger.debug("user_avatar_cdn_url_failed user=%s", user.id, exc_info=True)

    if tid or _has_stored_photo(user) or rev:
        return f"{base}{query}" if query else base
    return None


def user_avatar_leaderboard_url(user) -> str | None:
    """Same-origin avatar URL for public lists — reliable stream/CDN miss fallback in one hop."""
    tid = getattr(user, "telegram_id", None)
    rev = (getattr(user, "telegram_photo_revision", None) or "").strip()
    if not tid and not _has_stored_photo(user) and not rev:
        return None
    base = f"/api/users/{int(user.id)}/avatar"
    if rev:
        return f"{base}?v={rev}"
    if _has_stored_photo(user):
        return f"{base}?v=stored"
    return base


def _bytes_cache_key(user_id: int) -> str:
    return f"{_BYTES_CACHE_PREFIX}{int(user_id)}"


def _cache_get_avatar_bytes(user_id: int) -> tuple[bytes, str] | None:
    raw = cache.get(_bytes_cache_key(user_id))
    if isinstance(raw, dict):
        body = raw.get("body")
        ctype = raw.get("ctype") or "image/jpeg"
        if isinstance(body, (bytes, bytearray)) and body:
            return bytes(body), str(ctype)
    return None


def _cache_set_avatar_bytes(user_id: int, data: bytes, content_type: str) -> None:
    try:
        cache.set(
            _bytes_cache_key(user_id),
            {"body": data, "ctype": content_type},
            timeout=_BYTES_CACHE_TTL,
        )
    except Exception:  # noqa: BLE001
        logger.debug("user_avatar_bytes_cache_set_failed user=%s", user_id, exc_info=True)


def clear_user_profile_photo(user) -> list[str]:
    updated: list[str] = []
    if getattr(user, "profile_photo", None):
        try:
            user.profile_photo.delete(save=False)
        except Exception:  # noqa: BLE001
            logger.debug("profile_photo_delete_failed user=%s", user.id, exc_info=True)
        user.profile_photo = None
        updated.append("profile_photo")
    rev = (user.telegram_photo_revision or "").strip()
    if rev:
        user.telegram_photo_revision = ""
        updated.append("telegram_photo_revision")
    now = timezone.now()
    if user.profile_photo_updated_at != now:
        user.profile_photo_updated_at = now
        updated.append("profile_photo_updated_at")
    return updated


def _enqueue_profile_photo_sync(user, target: str, source_url: str | None) -> None:
    dedupe = f"{_PHOTO_SYNC_SCHEDULE_PREFIX}{user.id}:{target}"
    if cache.get(dedupe):
        return
    cache.set(dedupe, 1, timeout=_PHOTO_SYNC_SCHEDULE_TTL)
    from .tasks import sync_user_profile_photo_task

    sync_user_profile_photo_task.delay(int(user.id), target, source_url or None)


def nudge_profile_photo_sync(user) -> None:
    """After spend / leaderboard visibility — Celery fetch if DB avatar still missing."""
    if not getattr(user, "telegram_id", None):
        return
    if _has_stored_photo(user):
        return
    rev = (getattr(user, "telegram_photo_revision", None) or "").strip()
    if not rev:
        return
    _enqueue_profile_photo_sync(user, rev, None)


def maybe_schedule_profile_photo_sync(user, tg_user: Mapping[str, Any]) -> None:
    """Enqueue download when initData / login payload shows a new userpic revision."""
    photo_url = (tg_user.get("photo_url") or "").strip()
    target = normalize_photo_revision(photo_url)
    current = (getattr(user, "telegram_photo_revision", None) or "").strip()

    if target == current:
        if target and not _has_stored_photo(user):
            _enqueue_profile_photo_sync(user, target, photo_url or None)
        return

    if not target:
        fields = clear_user_profile_photo(user)
        if fields:
            user.save(update_fields=fields)
            try:
                cache.delete(_bytes_cache_key(user.id))
            except Exception:  # noqa: BLE001
                pass
        return

    _enqueue_profile_photo_sync(user, target, photo_url or None)


def _download_url(url: str) -> bytes | None:
    try:
        with httpx.Client(timeout=12.0, follow_redirects=True) as client:
            response = client.get(url)
            response.raise_for_status()
            body = response.content
            if body and len(body) <= 512 * 1024:
                return bytes(body)
    except httpx.HTTPError as exc:
        logger.info("profile_photo_url_fetch_failed url=%s err=%s", url[:80], exc)
    return None


def _bot_api_json(token: str, method: str, payload: dict[str, Any]) -> Any:
    with httpx.Client(timeout=12.0) as client:
        response = client.post(f"{TG_API}/bot{token}/{method}", json=payload)
        data = response.json()
    if not data.get("ok"):
        return None
    return data.get("result")


def _bot_profile_photo_bytes(token: str, telegram_id: int) -> bytes | None:
    result = _bot_api_json(
        token,
        "getUserProfilePhotos",
        {"user_id": int(telegram_id), "limit": 1},
    )
    if not isinstance(result, dict):
        return None
    photos = result.get("photos")
    if not isinstance(photos, list) or not photos:
        return None
    sizes = photos[0]
    if not isinstance(sizes, list) or not sizes:
        return None
    file_id = (sizes[-1].get("file_id") or "").strip()
    if not file_id:
        return None
    file_meta = _bot_api_json(token, "getFile", {"file_id": file_id})
    if not isinstance(file_meta, dict):
        return None
    file_path = (file_meta.get("file_path") or "").strip()
    if not file_path:
        return None
    url = f"{TG_API}/file/bot{token}/{file_path}"
    return _download_url(url)


def _fragment_photo_bytes(username: str) -> bytes | None:
    handle = (username or "").strip().lstrip("@")
    if not handle:
        return None
    try:
        from .fragment_client import lookup_stars_recipient

        info = lookup_stars_recipient(handle)
        raw = (info.get("photo_url") or "").strip()
        if raw.startswith("http://") or raw.startswith("https://"):
            return _download_url(raw)
    except Exception:  # noqa: BLE001
        logger.debug("profile_photo_fragment_failed handle=%s", handle, exc_info=True)
    return None


def _is_svg_payload(content_type: str, data: bytes) -> bool:
    ct = (content_type or "").lower()
    if "svg" in ct:
        return True
    return _guess_content_type("", data) == "image/svg+xml"


def _is_telegram_userpic_svg_url(url: str) -> bool:
    """Mini App photo_url often points at t.me/i/userpic/…/token.svg (colored initials)."""
    lower = (url or "").strip().lower()
    return bool(lower) and "userpic" in lower and lower.endswith(".svg")


def _raster_profile_photo_sources(
    *,
    telegram_id: int | None,
    telegram_username: str | None,
) -> tuple[bytes, str] | None:
    """JPEG/PNG/WebP from Bot API, Telethon, or Fragment — skip Telegram SVG userpics."""
    tid = int(telegram_id or 0)
    if tid > 0:
        from .services import get_or_create_app_config

        token = (get_or_create_app_config().bot_token or "").strip()
        if token:
            data = _bot_profile_photo_bytes(token, tid)
            if data:
                ct = _guess_content_type("", data)
                if not _is_svg_payload(ct, data):
                    return data, ct

        from .telethon_gifts import recipient_profile_photo_bytes

        payload = recipient_profile_photo_bytes(tid)
        if payload:
            data, ct = payload
            if data and not _is_svg_payload(ct, data):
                return data, ct

    data = _fragment_photo_bytes(telegram_username or "")
    if data:
        ct = _guess_content_type("", data)
        if not _is_svg_payload(ct, data):
            return data, ct
    return None


def fetch_profile_photo_bytes(
    *,
    telegram_id: int | None,
    telegram_username: str | None,
    source_url: str | None = None,
) -> tuple[bytes, str] | None:
    """Prefer real raster avatars; use Telegram SVG userpic only as last resort."""
    raster = _raster_profile_photo_sources(
        telegram_id=telegram_id,
        telegram_username=telegram_username,
    )
    if raster:
        return raster

    url = (source_url or "").strip()
    if url and not _is_telegram_userpic_svg_url(url):
        data = _download_url(url)
        if data:
            ct = _guess_content_type(url, data)
            if not _is_svg_payload(ct, data):
                return data, ct

    if url:
        data = _download_url(url)
        if data:
            return data, _guess_content_type(url, data)
    return None


def _guess_content_type(url: str, data: bytes) -> str:
    lower = (url or "").lower()
    if ".png" in lower or data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if ".webp" in lower or data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if ".svg" in lower or (data[:5] == b"<?xml" or b"<svg" in data[:200]):
        return "image/svg+xml"
    return "image/jpeg"


def persist_profile_photo(user, *, target_revision: str, data: bytes, content_type: str) -> None:
    ext = ".jpg"
    if "png" in content_type:
        ext = ".png"
    elif "webp" in content_type:
        ext = ".webp"
    elif "svg" in content_type:
        ext = ".svg"
    name = f"u{int(user.id)}{ext}"
    if getattr(user, "profile_photo", None):
        try:
            user.profile_photo.delete(save=False)
        except Exception:  # noqa: BLE001
            pass
    user.profile_photo.save(name, ContentFile(data), save=False)
    user.telegram_photo_revision = (target_revision or "")[:128]
    user.profile_photo_updated_at = timezone.now()
    user.save(
        update_fields=[
            "profile_photo",
            "telegram_photo_revision",
            "profile_photo_updated_at",
        ]
    )
    try:
        from .event_bus import publish_leaderboard_updated
        from .leaderboards import invalidate_leaderboards_cache

        invalidate_leaderboards_cache()
        publish_leaderboard_updated()
    except Exception:  # noqa: BLE001
        pass


def sync_user_profile_photo(
    user_id: int,
    target_revision: str,
    source_url: str | None = None,
) -> dict[str, Any]:
    from .models import User

    target = (target_revision or "").strip()[:128]
    if not target:
        return {"ok": True, "skipped": True, "reason": "empty_revision"}

    user = User.objects.filter(pk=int(user_id)).first()
    if not user:
        return {"ok": False, "error": "user_not_found"}

    current = (user.telegram_photo_revision or "").strip()
    if current == target and user.profile_photo:
        stored = (_stored_photo_name(user) or "").lower()
        if stored and not stored.endswith(".svg"):
            return {"ok": True, "skipped": True, "reason": "already_synced"}

    payload = fetch_profile_photo_bytes(
        telegram_id=user.telegram_id,
        telegram_username=user.telegram_username,
        source_url=source_url,
    )
    if not payload:
        return {"ok": False, "error": "fetch_failed"}

    data, content_type = payload
    persist_profile_photo(user, target_revision=target, data=data, content_type=content_type)
    _cache_set_avatar_bytes(user.id, data, content_type)
    return {"ok": True, "user_id": user.id, "revision": target}


def user_profile_photo_bytes(user, *, allow_fetch: bool = True) -> tuple[bytes, str] | None:
    """Serve stored bytes; optionally one-shot fetch + persist for cold users."""
    cached = _cache_get_avatar_bytes(user.id)
    if cached:
        return cached

    if _has_stored_photo(user):
        try:
            with user.profile_photo.open("rb") as fh:
                data = fh.read()
            if data:
                name = (user.profile_photo.name or "").lower()
                if name.endswith(".png"):
                    out = data, "image/png"
                elif name.endswith(".webp"):
                    out = data, "image/webp"
                elif name.endswith(".svg"):
                    out = data, "image/svg+xml"
                else:
                    out = data, "image/jpeg"
                _cache_set_avatar_bytes(user.id, out[0], out[1])
                return out
        except Exception:  # noqa: BLE001
            logger.debug("profile_photo_read_failed user=%s", user.id, exc_info=True)

    if not allow_fetch:
        return None

    payload = fetch_profile_photo_bytes(
        telegram_id=user.telegram_id,
        telegram_username=user.telegram_username,
        source_url=None,
    )
    if not payload:
        return None
    data, content_type = payload
    _cache_set_avatar_bytes(user.id, data, content_type)
    # Persist off the hot path — Celery already handles initData revision sync.
    rev = (user.telegram_photo_revision or "").strip() or _bytes_fingerprint(data)
    try:
        from .tasks import sync_user_profile_photo_task

        sync_user_profile_photo_task.delay(int(user.id), rev[:128], None)
    except Exception:  # noqa: BLE001
        try:
            persist_profile_photo(
                user,
                target_revision=rev[:128],
                data=data,
                content_type=content_type,
            )
        except Exception:  # noqa: BLE001
            logger.debug("profile_photo_lazy_persist_failed user=%s", user.id, exc_info=True)
    return data, content_type


def _bytes_fingerprint(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()[:32]