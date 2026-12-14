"""Persist Telegram profile photos for app users (revision-based sync)."""

from __future__ import annotations

import logging
from typing import Any, Mapping
from urllib.parse import urlparse

import httpx
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.utils import timezone

from .photo_urls import (
    decode_inline_photo_data_url,
    http_photo_source_url as _http_photo_source_url,
    is_inline_placeholder_photo_url,
    svg_visual_fingerprint,
)

logger = logging.getLogger(__name__)

# Backward-compatible alias (tests / callers).
is_non_fetchable_photo_url = is_inline_placeholder_photo_url

TG_API = "https://api.telegram.org"
_PHOTO_SYNC_SCHEDULE_PREFIX = "core:photo_sync_scheduled:v1:"
_PHOTO_SYNC_SCHEDULE_TTL = 300
# Coalesce rapid Telegram userpic changes — one R2 write after quiet period.
_PHOTO_SYNC_PENDING_PREFIX = "core:photo_sync_pending:v1:"
_PHOTO_SYNC_DEBOUNCE_SECONDS = 90
_PHOTO_SYNC_EXPEDITED_FLUSH_SECONDS = 15
_PHOTO_SYNC_PENDING_TTL = 6 * 3600
# Background entry warm — align with ``fragment_client.RECIPIENT_CACHE_TTL`` (90s).
_FRAGMENT_WARM_SCHEDULE_PREFIX = "core:fragment_warm_scheduled:v1:"
_FRAGMENT_WARM_INFLIGHT_PREFIX = "core:fragment_warm_inflight:v1:"
_FRAGMENT_WARM_INFLIGHT_TTL = 120
# Same identity as ``fragment:stars_recipient_v1:{handle}`` / blur-validate — per @username.
_FRAGMENT_WARM_RATE_PREFIX = "fragment_warm:recipient:v1:"
_FRAGMENT_WARM_RATE_MAX = 8
_FRAGMENT_WARM_RATE_WINDOW = 60
_BYTES_CACHE_PREFIX = "core:user_avatar_bytes:v1:"
_BYTES_CACHE_TTL = 6 * 3600
# Celery sync when Fragment only returns an inline SVG placeholder (no HTTP userpic).
_RASTER_SYNC_REVISION = "raster"


def _fragment_warm_handle_key(username: str) -> str:
    return (username or "").strip().lstrip("@").lower()


def _fragment_recipient_rate_limit_key(handle: str) -> str:
    return f"{_FRAGMENT_WARM_RATE_PREFIX}{_fragment_warm_handle_key(handle)}"


def _user_name_revision_key(user) -> str:
    first = (getattr(user, "telegram_first_name", None) or "").strip().casefold()
    last = (getattr(user, "telegram_last_name", None) or "").strip().casefold()
    return f"{first}|{last}"


def placeholder_photo_revision(
    user,
    *,
    photo_url: str | None = None,
    svg_data: bytes | None = None,
) -> str:
    """Revision for default avatars: name + SVG visuals (color / letter shapes)."""
    import hashlib

    if svg_data is None and photo_url:
        decoded = decode_inline_photo_data_url(photo_url)
        if decoded:
            svg_data = decoded[0]
    if not svg_data:
        return ""
    name_key = _user_name_revision_key(user)
    svg_key = svg_visual_fingerprint(svg_data)
    return hashlib.sha256(f"ph:{name_key}:{svg_key}".encode()).hexdigest()[:32]


def normalize_photo_revision(photo_url: str | None) -> str:
    """Stable fingerprint for a Telegram userpic URL (empty = no photo)."""
    raw = (photo_url or "").strip()
    if not raw or is_inline_placeholder_photo_url(raw):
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


def _avatar_url_query(user) -> str:
    rev = (getattr(user, "telegram_photo_revision", None) or "").strip()
    if rev:
        return f"?v={rev}"
    if _has_stored_photo(user):
        return "?v=stored"
    return ""


def _stored_media_public_url_or_api(
    user,
    *,
    storage_name: str,
    api_path: str,
) -> str | None:
    query = _avatar_url_query(user)
    if not storage_name:
        return None
    try:
        from django.core.files.storage import default_storage

        from config.storage_backends import stored_media_public_url

        if default_storage.exists(storage_name):
            pub = (stored_media_public_url(storage_name) or "").strip()
            if pub.startswith("https://"):
                return f"{pub}{query}" if query else pub
            return f"{api_path}{query}" if query else api_path
    except Exception:  # noqa: BLE001
        logger.debug("user_avatar_cdn_url_failed user=%s", user.id, exc_info=True)
    return f"{api_path}{query}" if query else api_path


def user_avatar_public_url(user) -> str | None:
    """Preview WebP (256px) — only when bytes exist in storage (no phantom API URLs)."""
    from django.core.files.storage import default_storage

    photo_name = _stored_photo_name(user)
    if not photo_name:
        return None
    try:
        if not default_storage.exists(photo_name):
            return None
    except Exception:  # noqa: BLE001
        return None
    return _stored_media_public_url_or_api(
        user,
        storage_name=photo_name,
        api_path=f"/api/users/{int(user.id)}/avatar",
    )


def user_avatar_thumb_public_url(user) -> str | None:
    """Thumb WebP (128px) — leaderboard / dense lists."""
    from django.core.files.storage import default_storage

    from .avatar_media import avatar_thumb_storage_name

    thumb_name = avatar_thumb_storage_name(int(user.id))
    if not _has_stored_photo(user):
        return None
    try:
        if not default_storage.exists(thumb_name):
            return None
    except Exception:  # noqa: BLE001
        return None
    return _stored_media_public_url_or_api(
        user,
        storage_name=thumb_name,
        api_path=f"/api/users/{int(user.id)}/avatar/thumb",
    )


def user_avatar_api_path(user) -> str | None:
    return user_avatar_public_url(user)


def user_avatar_leaderboard_url(user) -> str | None:
    return user_avatar_thumb_public_url(user)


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


def _clear_avatar_source_caches(user) -> None:
    """Drop Telethon/Redis avatar bytes before a real sync (stale cache caused revision/bytes drift)."""
    from .telethon_gifts import clear_app_user_profile_photo_cache

    clear_app_user_profile_photo_cache(
        telegram_id=getattr(user, "telegram_id", None),
        username=getattr(user, "telegram_username", None),
    )
    try:
        cache.delete(_bytes_cache_key(int(user.id)))
    except Exception:  # noqa: BLE001
        pass


def _delete_avatar_sidecar_files(user_id: int) -> None:
    from django.core.files.storage import default_storage

    from .avatar_media import avatar_thumb_storage_name

    thumb = avatar_thumb_storage_name(user_id)
    try:
        if default_storage.exists(thumb):
            default_storage.delete(thumb)
    except Exception:  # noqa: BLE001
        logger.debug("avatar_thumb_delete_failed user=%s", user_id, exc_info=True)


def clear_user_profile_photo(user) -> list[str]:
    updated: list[str] = []
    if getattr(user, "profile_photo", None):
        try:
            user.profile_photo.delete(save=False)
        except Exception:  # noqa: BLE001
            logger.debug("profile_photo_delete_failed user=%s", user.id, exc_info=True)
        user.profile_photo = None
        updated.append("profile_photo")
    _delete_avatar_sidecar_files(int(user.id))
    rev = (user.telegram_photo_revision or "").strip()
    if rev:
        user.telegram_photo_revision = ""
        updated.append("telegram_photo_revision")
    now = timezone.now()
    if user.profile_photo_updated_at != now:
        user.profile_photo_updated_at = now
        updated.append("profile_photo_updated_at")
    return updated


def _photo_sync_pending_key(user_id: int) -> str:
    return f"{_PHOTO_SYNC_PENDING_PREFIX}{int(user_id)}"


def _touch_debounced_profile_photo_sync(
    user,
    target: str,
    source_url: str | None,
    *,
    countdown: int | None = None,
) -> None:
    """Buffer latest target/source in Redis; flush to R2 only after user stops changing photo."""
    import time

    revision = (target or "").strip()[:128]
    if not revision:
        return
    uid = int(user.id)
    src_norm = (source_url or "").strip() or None
    key = _photo_sync_pending_key(uid)
    now = time.time()
    existing = cache.get(key)
    if (
        isinstance(existing, dict)
        and str(existing.get("target") or "").strip()[:128] == revision
        and (existing.get("source_url") or None) == src_norm
    ):
        # Repeated /me reconcile must not reset the quiet-period clock.
        updated_at = float(existing.get("updated_at") or now)
    else:
        updated_at = now
    cache.set(
        key,
        {
            "target": revision,
            "source_url": src_norm,
            "updated_at": updated_at,
        },
        timeout=_PHOTO_SYNC_PENDING_TTL,
    )
    delay = int(countdown if countdown is not None else _PHOTO_SYNC_DEBOUNCE_SECONDS)
    delay = max(5, min(delay, _PHOTO_SYNC_PENDING_TTL))
    from .tasks import flush_debounced_profile_photo_sync_task

    flush_debounced_profile_photo_sync_task.apply_async(args=[uid], countdown=delay)


def _enqueue_profile_photo_sync(user, target: str, source_url: str | None) -> None:
    _touch_debounced_profile_photo_sync(user, target, source_url)


def schedule_expedited_profile_photo_flush(user) -> bool:
    """Mini App background — commit pending userpic to R2 soon (still coalesces bursts)."""
    uid = int(user.id)
    pending = cache.get(_photo_sync_pending_key(uid))
    if not isinstance(pending, dict) or not (pending.get("target") or "").strip():
        return False
    _touch_debounced_profile_photo_sync(
        user,
        str(pending.get("target") or ""),
        pending.get("source_url"),
        countdown=_PHOTO_SYNC_EXPEDITED_FLUSH_SECONDS,
    )
    return True


def run_flush_debounced_profile_photo_sync(user_id: int) -> dict[str, Any]:
    import time

    uid = int(user_id)
    key = _photo_sync_pending_key(uid)
    pending = cache.get(key)
    if not isinstance(pending, dict):
        return {"ok": True, "skipped": True, "reason": "no_pending"}
    updated_at = float(pending.get("updated_at") or 0)
    quiet_for = time.time() - updated_at
    if quiet_for < _PHOTO_SYNC_DEBOUNCE_SECONDS - 1:
        from .tasks import flush_debounced_profile_photo_sync_task

        remaining = max(5, int(_PHOTO_SYNC_DEBOUNCE_SECONDS - quiet_for))
        flush_debounced_profile_photo_sync_task.apply_async(args=[uid], countdown=remaining)
        return {"ok": True, "skipped": True, "reason": "still_changing", "reschedule_in": remaining}

    target = str(pending.get("target") or "").strip()[:128]
    source_url = pending.get("source_url")
    if not target:
        try:
            cache.delete(key)
        except Exception:  # noqa: BLE001
            pass
        return {"ok": True, "skipped": True, "reason": "empty_target"}

    snapshot_at = updated_at
    result = sync_user_profile_photo(uid, target, source_url)
    current = cache.get(key)
    if isinstance(current, dict) and float(current.get("updated_at") or 0) > snapshot_at:
        from .tasks import flush_debounced_profile_photo_sync_task

        flush_debounced_profile_photo_sync_task.apply_async(
            args=[uid],
            countdown=_PHOTO_SYNC_DEBOUNCE_SECONDS,
        )
        return {**result, "rescheduled": True}
    if not result.get("ok"):
        from .tasks import flush_debounced_profile_photo_sync_task

        flush_debounced_profile_photo_sync_task.apply_async(args=[uid], countdown=60)
        return result
    try:
        cache.delete(key)
    except Exception:  # noqa: BLE001
        pass
    return result


def _enqueue_raster_avatar_sync(user) -> None:
    """Bot API / Telethon fetch when Fragment has no downloadable userpic URL."""
    if not getattr(user, "telegram_id", None) and not (getattr(user, "telegram_username", None) or "").strip():
        return
    _enqueue_profile_photo_sync(user, _RASTER_SYNC_REVISION, None)


_PHOTO_WEBP_UPGRADE_PREFIX = "core:photo_webp_upgrade:v1:"


def avatar_needs_webp_upgrade(user) -> bool:
    """Legacy JPEG/PNG/SVG on R2 or preview WebP without a thumb sidecar."""
    stored = (_stored_photo_name(user) or "").lower()
    if not stored:
        return False
    if stored.endswith(".svg"):
        return True
    if stored.endswith((".jpg", ".jpeg", ".png")):
        return True
    if stored.endswith(".webp"):
        from django.core.files.storage import default_storage

        from .avatar_media import avatar_thumb_storage_name

        return not default_storage.exists(avatar_thumb_storage_name(int(user.id)))
    return False


def upgrade_user_avatar_webp_from_storage(user) -> dict[str, Any]:
    """Re-encode bytes already in storage (no Telegram round-trip)."""
    if not _has_stored_photo(user):
        return {"ok": True, "skipped": True, "reason": "no_photo"}
    if not avatar_needs_webp_upgrade(user):
        return {"ok": True, "skipped": True, "reason": "not_needed"}
    try:
        with user.profile_photo.open("rb") as fh:
            raw = fh.read()
        if not raw:
            return {"ok": False, "error": "empty_file"}
        name = (_stored_photo_name(user) or "").lower()
        ct = _guess_content_type(name, raw)
        rev = (user.telegram_photo_revision or "").strip() or _bytes_fingerprint(raw)
        persist_profile_photo(user, target_revision=rev[:128], data=raw, content_type=ct)
        return {"ok": True, "user_id": user.id, "upgraded": True}
    except Exception as exc:  # noqa: BLE001
        logger.exception("upgrade_user_avatar_webp_failed user=%s", user.id)
        return {"ok": False, "error": str(exc)[:200]}


def _enqueue_avatar_webp_upgrade(user) -> None:
    dedupe = f"{_PHOTO_WEBP_UPGRADE_PREFIX}{user.id}"
    if cache.get(dedupe):
        return
    cache.set(dedupe, 1, timeout=_PHOTO_SYNC_SCHEDULE_TTL)
    from .tasks import upgrade_user_avatar_webp_task

    upgrade_user_avatar_webp_task.delay(int(user.id))


def _stored_photo_is_legacy_placeholder_svg(user) -> bool:
    stored = (_stored_photo_name(user) or "").lower()
    return bool(stored) and stored.endswith(".svg")


def _stored_custom_raster_photo(user) -> bool:
    """Real uploaded photo on R2 (not Telegram default SVG placeholder)."""
    if not _has_stored_photo(user) or _stored_photo_is_legacy_placeholder_svg(user):
        return False
    stored = (_stored_photo_name(user) or "").lower()
    return stored.endswith((".webp", ".jpg", ".jpeg", ".png"))


def _revision_from_photo_url(user, photo_url: str | None) -> str:
    raw = (photo_url or "").strip()
    if not raw:
        return ""
    if is_inline_placeholder_photo_url(raw):
        return placeholder_photo_revision(user, photo_url=raw)
    return normalize_photo_revision(raw)


def _revision_from_recipient_info(user, info: dict) -> str:
    photo_url = (info.get("photo_url") or "").strip()
    placeholder = bool(info.get("photo_is_placeholder")) or is_inline_placeholder_photo_url(photo_url)
    if placeholder:
        return placeholder_photo_revision(user, photo_url=photo_url or None)
    return normalize_photo_revision(photo_url) if photo_url else ""


def _invalidate_fragment_recipient_if_stale(
    user,
    info: dict,
    *,
    expected_revision: str = "",
) -> bool:
    """Return True when cached Fragment row disagrees with initData / DB revision."""
    from .fragment_client import invalidate_stars_recipient_cache

    handle = (getattr(user, "telegram_username", None) or "").strip().lstrip("@")
    if not handle:
        return False
    cached_rev = _revision_from_recipient_info(user, info)
    current = (getattr(user, "telegram_photo_revision", None) or "").strip()
    expected = (expected_revision or "").strip()
    stale = False
    if expected and cached_rev and cached_rev != expected:
        stale = True
    elif expected and not cached_rev and expected != current:
        stale = True
    elif not expected and cached_rev and current and cached_rev != current:
        stale = True
    photo_url = (info.get("photo_url") or "").strip()
    placeholder = bool(info.get("photo_is_placeholder")) or is_inline_placeholder_photo_url(photo_url)
    if placeholder and _stored_custom_raster_photo(user):
        stale = True
    if stale:
        invalidate_stars_recipient_cache(handle)
    return stale


def _avatar_stored_and_servable(user) -> bool:
    """True when preview bytes exist in storage (revision alone is not enough)."""
    return user_avatar_public_url(user) is not None


def reconcile_profile_photo_with_initdata(user, photo_url: str | None) -> None:
    """Compare Mini App initData userpic with DB + Fragment cache; enqueue sync if drift."""
    init_rev = _revision_from_photo_url(user, photo_url)
    current = (getattr(user, "telegram_photo_revision", None) or "").strip()
    if (
        init_rev
        and init_rev == current
        and not avatar_needs_webp_upgrade(user)
        and _avatar_stored_and_servable(user)
    ):
        maybe_schedule_telethon_profile_photo_check(user)
        return
    handle = (getattr(user, "telegram_username", None) or "").strip().lstrip("@")
    if handle:
        from .fragment_client import cached_stars_recipient

        cached = cached_stars_recipient(handle)
        if isinstance(cached, dict):
            _invalidate_fragment_recipient_if_stale(user, cached, expected_revision=init_rev)
    raw_photo = (photo_url or "").strip()
    if init_rev:
        _enqueue_profile_photo_sync(user, init_rev, raw_photo or None)
        maybe_schedule_telethon_profile_photo_check(user)
        return
    if raw_photo and not _avatar_stored_and_servable(user):
        # initData userpic present but revision decode failed — still sync with source URL.
        _enqueue_profile_photo_sync(user, _RASTER_SYNC_REVISION, raw_photo)
        maybe_schedule_telethon_profile_photo_check(user)
        return
    if _stored_custom_raster_photo(user):
        _enqueue_raster_avatar_sync(user)
    elif not _avatar_stored_and_servable(user) and (
        getattr(user, "telegram_username", None) or ""
    ).strip():
        # Default Telegram userpic (Fragment / t.me SVG) — no custom upload, empty initData URL.
        _enqueue_raster_avatar_sync(user)
    maybe_schedule_telethon_profile_photo_check(user)


def _apply_photo_sync_from_recipient_info(user, info: dict) -> None:
    photo_url = (info.get("photo_url") or "").strip()
    placeholder = bool(info.get("photo_is_placeholder")) or is_inline_placeholder_photo_url(photo_url)
    if placeholder:
        if _stored_custom_raster_photo(user):
            _enqueue_raster_avatar_sync(user)
            return
        rev = placeholder_photo_revision(user, photo_url=photo_url or None)
        current = (getattr(user, "telegram_photo_revision", None) or "").strip()
        needs = (
            not _has_stored_photo(user)
            or _stored_photo_is_legacy_placeholder_svg(user)
            or avatar_needs_webp_upgrade(user)
            or (rev and rev != current)
        )
        if needs and photo_url:
            _enqueue_profile_photo_sync(user, rev or _RASTER_SYNC_REVISION, photo_url)
        elif needs:
            _enqueue_raster_avatar_sync(user)
        return
    fragment_rev = normalize_photo_revision(photo_url) if photo_url else ""
    current = (getattr(user, "telegram_photo_revision", None) or "").strip()
    if fragment_rev and fragment_rev != current:
        _enqueue_profile_photo_sync(user, fragment_rev, photo_url or None)
        return
    if fragment_rev and not _has_stored_photo(user):
        _enqueue_profile_photo_sync(user, fragment_rev, photo_url or None)
        return
    if not fragment_rev and _stored_custom_raster_photo(user):
        _enqueue_raster_avatar_sync(user)
        return
    if not fragment_rev and not _has_stored_photo(user):
        _enqueue_raster_avatar_sync(user)


def refresh_profile_photo_from_fragment_sync(user_id: int) -> None:
    """Off-request: Fragment stars recipient lookup (Redis cache) + R2 avatar sync if needed."""
    from .fragment_client import cached_stars_recipient
    from .models import User
    from .rate_limit import allow_request

    user = (
        User.objects.filter(pk=int(user_id))
        .only(
            "id",
            "telegram_username",
            "telegram_first_name",
            "telegram_last_name",
            "telegram_photo_revision",
            "profile_photo",
        )
        .first()
    )
    if not user:
        return
    handle = (getattr(user, "telegram_username", None) or "").strip().lstrip("@")
    if not handle:
        return

    info = cached_stars_recipient(handle)
    if info is not None:
        if not _invalidate_fragment_recipient_if_stale(user, info):
            _apply_photo_sync_from_recipient_info(user, info)
            return

    inflight_key = f"{_FRAGMENT_WARM_INFLIGHT_PREFIX}{handle.lower()}"
    if not cache.add(inflight_key, 1, timeout=_FRAGMENT_WARM_INFLIGHT_TTL):
        return
    try:
        if not allow_request(
            key=_fragment_recipient_rate_limit_key(handle),
            max_requests=_FRAGMENT_WARM_RATE_MAX,
            window_seconds=_FRAGMENT_WARM_RATE_WINDOW,
        ):
            logger.info("fragment_warm_rate_limited handle=@%s", handle)
            return
        try:
            from .services import lookup_stars_recipient

            info = lookup_stars_recipient(handle)
        except Exception:  # noqa: BLE001
            logger.debug("fragment_avatar_check_failed user=%s", user.id, exc_info=True)
            return
        if isinstance(info, dict):
            _apply_photo_sync_from_recipient_info(user, info)
        maybe_schedule_telethon_profile_photo_check(user)
    finally:
        try:
            cache.delete(inflight_key)
        except Exception:  # noqa: BLE001
            pass


_TELETHON_PHOTO_FP_PREFIX = "core:telethon_photo_fp:v1:"
_TELETHON_PHOTO_CHECK_SCHEDULE_PREFIX = "core:telethon_photo_check_scheduled:v1:"
_TELETHON_PHOTO_CHECK_SCHEDULE_TTL = 15 * 60
_TELETHON_PHOTO_FP_CACHE_TTL = 30 * 24 * 3600


def maybe_schedule_telethon_profile_photo_check(user) -> None:
    """Throttled background MTProto photo version check (never blocks HTTP)."""
    tid = int(getattr(user, "telegram_id", None) or 0)
    if tid <= 0:
        return
    uid = int(user.id)
    schedule_key = f"{_TELETHON_PHOTO_CHECK_SCHEDULE_PREFIX}{uid}"
    if not cache.add(schedule_key, 1, timeout=_TELETHON_PHOTO_CHECK_SCHEDULE_TTL):
        return
    try:
        from .tasks import telethon_profile_photo_check_task

        telethon_profile_photo_check_task.delay(uid)
    except Exception:  # noqa: BLE001
        import threading

        logger.debug("telethon_photo_check_celery_fallback user=%s", uid, exc_info=True)
        threading.Thread(
            target=run_telethon_profile_photo_check,
            args=(uid,),
            daemon=True,
        ).start()


def run_telethon_profile_photo_check(user_id: int) -> dict[str, Any]:
    """MTProto entry warm: gift @ resolve + profile photo fingerprint (R2 sync on change)."""
    from .models import User
    from .telethon_gifts import (
        _gift_recipient_resolve_cache_key,
        clear_app_user_profile_photo_cache,
        entry_self_telethon_warm,
        GIFT_RECIPIENT_RESOLVE_CACHE_TTL,
    )

    user = (
        User.objects.filter(pk=int(user_id))
        .only(
            "id",
            "telegram_id",
            "telegram_username",
            "telegram_photo_revision",
            "profile_photo",
        )
        .first()
    )
    if not user:
        return {"ok": False, "error": "user_not_found"}
    tid = int(user.telegram_id or 0)
    if tid <= 0:
        return {"ok": True, "skipped": True, "reason": "no_telegram_id"}

    handle = (user.telegram_username or "").strip().lstrip("@")
    gift_warmed = False
    try:
        gift_info, fingerprint = entry_self_telethon_warm(tid, username=handle or None)
    except Exception:  # noqa: BLE001
        logger.info("telethon_entry_warm_failed user=%s", user.id, exc_info=True)
        return {"ok": False, "error": "fingerprint_failed"}
    if handle and isinstance(gift_info, dict) and gift_info.get("telegram_id"):
        gift_warmed = True
        try:
            cache.set(
                _gift_recipient_resolve_cache_key(handle),
                gift_info,
                timeout=GIFT_RECIPIENT_RESOLVE_CACHE_TTL,
            )
        except Exception:  # noqa: BLE001
            pass
    if fingerprint is None:
        return {"ok": False, "error": "fingerprint_failed"}

    fp = (fingerprint or "mt:none").strip()[:128]
    fp_key = f"{_TELETHON_PHOTO_FP_PREFIX}{user.id}"
    previous = cache.get(fp_key)
    if previous is None:
        cache.set(fp_key, fp, timeout=_TELETHON_PHOTO_FP_CACHE_TTL)
        return {
            "ok": True,
            "user_id": user.id,
            "bootstrapped": True,
            "fingerprint": fp,
            "gift_recipient_warmed": gift_warmed,
        }

    if previous == fp:
        return {
            "ok": True,
            "skipped": True,
            "reason": "unchanged",
            "fingerprint": fp,
            "gift_recipient_warmed": gift_warmed,
        }

    cache.set(fp_key, fp, timeout=_TELETHON_PHOTO_FP_CACHE_TTL)
    clear_app_user_profile_photo_cache(telegram_id=tid, username=handle or None)
    if handle:
        from .fragment_client import invalidate_stars_recipient_cache

        invalidate_stars_recipient_cache(handle)

    _enqueue_raster_avatar_sync(user)
    return {
        "ok": True,
        "user_id": user.id,
        "changed": True,
        "fingerprint": fp,
        "gift_recipient_warmed": gift_warmed,
    }


def maybe_refresh_profile_photo_from_fragment(user) -> None:
    """On app entry — warm ``fragment:stars_recipient`` in Celery (non-blocking for /me)."""
    from .fragment_client import RECIPIENT_CACHE_TTL, cached_stars_recipient

    handle = (getattr(user, "telegram_username", None) or "").strip().lstrip("@")
    if not handle:
        return

    cached = cached_stars_recipient(handle)
    if cached is not None:
        if not _invalidate_fragment_recipient_if_stale(user, cached):
            _apply_photo_sync_from_recipient_info(user, cached)
            maybe_schedule_telethon_profile_photo_check(user)
            return

    schedule_key = f"{_FRAGMENT_WARM_SCHEDULE_PREFIX}{_fragment_warm_handle_key(handle)}"
    if not cache.add(schedule_key, 1, timeout=int(RECIPIENT_CACHE_TTL)):
        maybe_schedule_telethon_profile_photo_check(user)
        return

    from .tasks import warm_fragment_recipient_for_user_task

    try:
        warm_fragment_recipient_for_user_task.delay(int(user.id))
    except Exception:  # noqa: BLE001
        import threading

        logger.debug("fragment_warm_celery_fallback user=%s", user.id, exc_info=True)
        threading.Thread(
            target=refresh_profile_photo_from_fragment_sync,
            args=(int(user.id),),
            daemon=True,
        ).start()
    maybe_schedule_telethon_profile_photo_check(user)


def nudge_profile_photo_sync(user) -> None:
    """After spend / leaderboard visibility — Celery fetch if DB avatar still missing."""
    if avatar_needs_webp_upgrade(user):
        _enqueue_avatar_webp_upgrade(user)
        return
    if not getattr(user, "telegram_id", None):
        return
    stored = (_stored_photo_name(user) or "").lower()
    if stored and not stored.endswith(".svg"):
        return
    rev = (getattr(user, "telegram_photo_revision", None) or "").strip()
    if rev:
        _enqueue_profile_photo_sync(user, rev, None)
    else:
        _enqueue_raster_avatar_sync(user)


def sync_user_profile_photo_now(user) -> bool:
    """Best-effort synchronous avatar fetch (Fragment placeholder, Bot API, Telethon)."""
    if avatar_needs_webp_upgrade(user) and _has_stored_photo(user):
        upgrade_user_avatar_webp_from_storage(user)
        user.refresh_from_db(fields=["profile_photo", "telegram_photo_revision"])
        if user_avatar_api_path(user):
            return True

    if user_avatar_api_path(user):
        return True

    handle = (getattr(user, "telegram_username", None) or "").strip().lstrip("@")
    source_url: str | None = None
    info: dict | None = None
    if handle:
        from .fragment_client import cached_stars_recipient

        info = cached_stars_recipient(handle)
        if info is None:
            try:
                from .rate_limit import allow_request

                if allow_request(
                    key=_fragment_recipient_rate_limit_key(handle),
                    max_requests=_FRAGMENT_WARM_RATE_MAX,
                    window_seconds=_FRAGMENT_WARM_RATE_WINDOW,
                ):
                    from .services import lookup_stars_recipient

                    info = lookup_stars_recipient(handle)
            except Exception:  # noqa: BLE001
                logger.debug("sync_profile_photo_fragment_failed user=%s", user.id, exc_info=True)
        if isinstance(info, dict):
            source_url = (info.get("photo_url") or "").strip() or None

    payload = fetch_profile_photo_bytes(
        telegram_id=user.telegram_id,
        telegram_username=user.telegram_username,
        source_url=source_url,
    )
    if not payload:
        if handle:
            refresh_profile_photo_from_fragment_sync(int(user.id))
        return bool(user_avatar_api_path(user))

    data, content_type = payload
    ct = (content_type or "").lower()
    is_svg = "svg" in ct or _guess_content_type("", data) == "image/svg+xml"
    placeholder = bool(source_url and is_inline_placeholder_photo_url(source_url)) or is_svg
    if placeholder:
        rev = placeholder_photo_revision(
            user,
            photo_url=source_url,
            svg_data=data if is_svg else None,
        )
    else:
        rev = (normalize_photo_revision(source_url or "") or _bytes_fingerprint(data))[:128]
    if not rev:
        rev = _RASTER_SYNC_REVISION
    persist_profile_photo(user, target_revision=rev, data=data, content_type=content_type)
    user.refresh_from_db(fields=["profile_photo", "telegram_photo_revision"])
    return bool(user_avatar_api_path(user))


def ensure_user_avatar_photo_url(user) -> str | None:
    """Open-web ``/me/avatar``: stored URL or sync-on-demand."""
    url = user_avatar_api_path(user)
    if url:
        return url
    if sync_user_profile_photo_now(user):
        return user_avatar_api_path(user)
    return None


def maybe_schedule_profile_photo_sync(user, tg_user: Mapping[str, Any]) -> None:
    """Enqueue download when initData / login payload shows a new userpic revision."""
    photo_url = (tg_user.get("photo_url") or "").strip()
    if photo_url and is_inline_placeholder_photo_url(photo_url):
        rev = placeholder_photo_revision(user, photo_url=photo_url)
        current = (getattr(user, "telegram_photo_revision", None) or "").strip()
        needs = (
            not _has_stored_photo(user)
            or _stored_photo_is_legacy_placeholder_svg(user)
            or avatar_needs_webp_upgrade(user)
            or (rev and rev != current)
        )
        if needs:
            _enqueue_profile_photo_sync(user, rev or _RASTER_SYNC_REVISION, photo_url)
        return
    target = normalize_photo_revision(photo_url)
    current = (getattr(user, "telegram_photo_revision", None) or "").strip()

    if not target:
        # Login Widget often omits photo_url (no default userpic). Do not wipe storage.
        if _has_stored_photo(user):
            return
        if (getattr(user, "telegram_username", None) or "").strip():
            _enqueue_raster_avatar_sync(user)
            return
        fields = clear_user_profile_photo(user)
        if fields:
            user.save(update_fields=fields)
            try:
                cache.delete(_bytes_cache_key(user.id))
            except Exception:  # noqa: BLE001
                pass
        return

    if target == current:
        if target and not _has_stored_photo(user):
            _enqueue_profile_photo_sync(user, target, photo_url or None)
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
        logger.info(
            "profile_photo_bot_api_error method=%s description=%s",
            method,
            (data.get("description") or "")[:160],
        )
        return None
    return data.get("result")


def _telegram_custom_profile_photo_missing(user) -> bool:
    """True when Bot API reports no profile photos (user removed custom avatar)."""
    tid = int(getattr(user, "telegram_id", None) or 0)
    if tid <= 0:
        return False
    from .services import get_or_create_app_config

    token = (get_or_create_app_config().bot_token or "").strip()
    if not token:
        return False
    result = _bot_api_json(
        token,
        "getUserProfilePhotos",
        {"user_id": tid, "limit": 1},
    )
    if not isinstance(result, dict):
        return False
    try:
        total = int(result.get("total_count") or 0)
    except (TypeError, ValueError):
        total = 0
    photos = result.get("photos")
    return total <= 0 or not isinstance(photos, list) or not photos


def _bot_profile_photo_bytes(token: str, telegram_id: int) -> bytes | None:
    result = _bot_api_json(
        token,
        "getUserProfilePhotos",
        {"user_id": int(telegram_id), "limit": 1},
    )
    if not isinstance(result, dict):
        logger.info("profile_photo_bot_api_empty telegram_id=%s reason=bad_payload", telegram_id)
        return None
    photos = result.get("photos")
    total = result.get("total_count")
    if not isinstance(photos, list) or not photos:
        logger.info(
            "profile_photo_bot_api_empty telegram_id=%s total_count=%s",
            telegram_id,
            total,
        )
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


def _fragment_recipient_photo_url_raw(username: str) -> str | None:
    handle = (username or "").strip().lstrip("@")
    if not handle:
        return None
    try:
        from .fragment_client import cached_stars_recipient
        from .services import lookup_stars_recipient

        info = cached_stars_recipient(handle)
        if not isinstance(info, dict):
            info = lookup_stars_recipient(handle)
        if not isinstance(info, dict):
            return None
        raw = (info.get("photo_url") or "").strip()
        return raw or None
    except Exception:  # noqa: BLE001
        logger.debug("profile_photo_fragment_failed handle=%s", handle, exc_info=True)
        return None


def _fragment_photo_bytes(username: str) -> bytes | None:
    raw = _fragment_recipient_photo_url_raw(username)
    if not raw:
        return None
    if raw.startswith("http://") or raw.startswith("https://"):
        return _download_url(raw)
    decoded = decode_inline_photo_data_url(raw)
    if decoded:
        return decoded[0]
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

        from .telethon_gifts import app_user_profile_photo_bytes

        payload = app_user_profile_photo_bytes(tid, username=telegram_username)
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

    url = _http_photo_source_url(source_url)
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

    raw_src = (source_url or "").strip()
    inline = decode_inline_photo_data_url(raw_src)
    if inline:
        return inline

    frag_raw = _fragment_recipient_photo_url_raw(telegram_username or "")
    if frag_raw:
        if is_inline_placeholder_photo_url(frag_raw):
            frag_inline = decode_inline_photo_data_url(frag_raw)
            if frag_inline:
                return frag_inline
        frag_http = _http_photo_source_url(frag_raw)
        if frag_http:
            data = _download_url(frag_http)
            if data:
                return data, _guess_content_type(frag_http, data)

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
    from django.core.files.storage import default_storage

    from .avatar_media import (
        avatar_preview_storage_name,
        avatar_thumb_storage_name,
        raster_avatar_webp_variants,
        rasterize_svg_webp_variants,
    )

    uid = int(user.id)
    if getattr(user, "profile_photo", None):
        try:
            user.profile_photo.delete(save=False)
        except Exception:  # noqa: BLE001
            pass
    _delete_avatar_sidecar_files(uid)

    ct = (content_type or "").lower()
    is_svg = "svg" in ct or _guess_content_type("", data) == "image/svg+xml"
    if is_svg:
        variants = rasterize_svg_webp_variants(data)
        if variants:
            thumb_bytes, preview_bytes = variants
            preview_name = avatar_preview_storage_name(uid)
            thumb_name = avatar_thumb_storage_name(uid)
            user.profile_photo.save(
                preview_name.rsplit("/", 1)[-1],
                ContentFile(preview_bytes),
                save=False,
            )
            if user.profile_photo.name != preview_name:
                user.profile_photo.name = preview_name
            default_storage.save(thumb_name, ContentFile(thumb_bytes))
        else:
            name = f"u{uid}.svg"
            user.profile_photo.save(name, ContentFile(data), save=False)
    else:
        variants = raster_avatar_webp_variants(data)
        if not variants:
            ext = ".jpg"
            if "png" in ct:
                ext = ".png"
            elif "webp" in ct:
                ext = ".webp"
            name = f"u{uid}{ext}"
            user.profile_photo.save(name, ContentFile(data), save=False)
        else:
            thumb_bytes, preview_bytes = variants
            preview_name = avatar_preview_storage_name(uid)
            thumb_name = avatar_thumb_storage_name(uid)
            user.profile_photo.save(
                preview_name.rsplit("/", 1)[-1],
                ContentFile(preview_bytes),
                save=False,
            )
            if user.profile_photo.name != preview_name:
                user.profile_photo.name = preview_name
            default_storage.save(thumb_name, ContentFile(thumb_bytes))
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
        cache.delete(_bytes_cache_key(uid))
    except Exception:  # noqa: BLE001
        pass
    try:
        from .event_bus import publish_leaderboard_updated
        from .leaderboards import invalidate_leaderboards_cache

        invalidate_leaderboards_cache()
        publish_leaderboard_updated()
    except Exception:  # noqa: BLE001
        pass


def reencode_stored_user_avatars(*, limit: int = 0) -> dict[str, int]:
    """Re-render stored raster avatars to WebP thumb + preview (in-place migration)."""
    from .models import User

    qs = User.objects.exclude(profile_photo="").order_by("id")
    if limit > 0:
        qs = qs[:limit]
    upgraded = 0
    skipped = 0
    failed = 0
    for user in qs.iterator():
        if not avatar_needs_webp_upgrade(user):
            skipped += 1
            continue
        result = upgrade_user_avatar_webp_from_storage(user)
        if result.get("ok") and result.get("upgraded"):
            upgraded += 1
        elif result.get("ok"):
            skipped += 1
        else:
            failed += 1
    return {"upgraded": upgraded, "skipped": skipped, "failed": failed}


def sync_user_profile_photo(
    user_id: int,
    target_revision: str,
    source_url: str | None = None,
) -> dict[str, Any]:
    from .models import User

    target = (target_revision or "").strip()[:128]
    if not target:
        return {"ok": True, "skipped": True, "reason": "empty_revision"}
    raster_job = target == _RASTER_SYNC_REVISION

    user = User.objects.filter(pk=int(user_id)).first()
    if not user:
        return {"ok": False, "error": "user_not_found"}

    if avatar_needs_webp_upgrade(user):
        return upgrade_user_avatar_webp_from_storage(user)

    current = (user.telegram_photo_revision or "").strip()
    if not raster_job and current == target and user.profile_photo:
        stored = (_stored_photo_name(user) or "").lower()
        if stored.endswith(".webp") and _avatar_stored_and_servable(user):
            return {"ok": True, "skipped": True, "reason": "already_synced"}

    _clear_avatar_source_caches(user)
    payload = fetch_profile_photo_bytes(
        telegram_id=user.telegram_id,
        telegram_username=user.telegram_username,
        source_url=(source_url or "").strip() or None,
    )
    if not payload:
        if raster_job and _stored_custom_raster_photo(user) and _telegram_custom_profile_photo_missing(user):
            fields = clear_user_profile_photo(user)
            if fields:
                user.save(update_fields=fields)
            return {"ok": True, "user_id": user.id, "cleared": True}
        return {"ok": False, "error": "fetch_failed"}

    data, content_type = payload
    src = (source_url or "").strip() or None
    ct = (content_type or "").lower()
    is_svg = "svg" in ct or _guess_content_type("", data) == "image/svg+xml"
    placeholder = bool(src and is_inline_placeholder_photo_url(src)) or is_svg
    if raster_job:
        if placeholder:
            effective_rev = (
                placeholder_photo_revision(user, photo_url=src, svg_data=data if is_svg else None)
                or _bytes_fingerprint(data)[:128]
            )
        else:
            effective_rev = _bytes_fingerprint(data)[:128]
    else:
        effective_rev = target
    if (
        raster_job
        and current
        and effective_rev == current
        and _stored_custom_raster_photo(user)
        and not _stored_photo_is_legacy_placeholder_svg(user)
    ):
        return {"ok": True, "skipped": True, "reason": "already_synced"}
    if (
        not raster_job
        and placeholder
        and current
        and effective_rev == current
        and _avatar_stored_and_servable(user)
    ):
        return {"ok": True, "skipped": True, "reason": "already_synced"}

    persist_profile_photo(user, target_revision=effective_rev, data=data, content_type=content_type)
    stored = user_profile_photo_bytes(user, allow_fetch=False)
    if stored:
        _cache_set_avatar_bytes(user.id, stored[0], stored[1])
    return {"ok": True, "user_id": user.id, "revision": effective_rev}


def _schedule_avatar_sync_nudge(user) -> None:
    """Never block HTTP workers on Bot/Telethon — background Celery only."""
    if not getattr(user, "telegram_id", None) and not (getattr(user, "telegram_username", None) or "").strip():
        return
    try:
        _enqueue_raster_avatar_sync(user)
    except Exception:  # noqa: BLE001
        logger.debug("avatar_sync_nudge_schedule_failed user=%s", user.id, exc_info=True)


def user_profile_photo_thumb_bytes(
    user,
    *,
    allow_fetch: bool = True,
) -> tuple[bytes, str] | None:
    from django.core.files.storage import default_storage

    from .avatar_media import avatar_thumb_storage_name

    thumb_name = avatar_thumb_storage_name(int(user.id))
    try:
        if default_storage.exists(thumb_name):
            with default_storage.open(thumb_name, "rb") as fh:
                data = fh.read()
            if data:
                return data, "image/webp"
    except Exception:  # noqa: BLE001
        logger.debug("profile_photo_thumb_read_failed user=%s", user.id, exc_info=True)

    if _has_stored_photo(user):
        name = (_stored_photo_name(user) or "").lower()
        if name.endswith(".webp"):
            try:
                with user.profile_photo.open("rb") as fh:
                    data = fh.read()
                if data:
                    return data, "image/webp"
            except Exception:  # noqa: BLE001
                logger.debug("profile_photo_preview_as_thumb_failed user=%s", user.id, exc_info=True)
        elif not name.endswith(".svg"):
            payload = user_profile_photo_bytes(user, allow_fetch=False)
            if payload:
                return payload

    if allow_fetch:
        _schedule_avatar_sync_nudge(user)
    return None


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

    if allow_fetch:
        _schedule_avatar_sync_nudge(user)
    return None


def probe_profile_photo_sources(
    *,
    telegram_id: int | None,
    telegram_username: str | None,
    source_url: str | None = None,
) -> dict[str, Any]:
    """Per-source outcome for ops / management command (no persist)."""
    tid = int(telegram_id or 0)
    handle = (telegram_username or "").strip().lstrip("@")
    out: dict[str, Any] = {
        "telegram_id": tid,
        "username": handle,
        "source_url": _http_photo_source_url(source_url),
        "bot_api": "skipped",
        "telethon": "skipped",
        "fragment_https": "skipped",
        "fragment_data_svg": "skipped",
        "initdata_url": "skipped",
        "initdata_data_svg": "skipped",
    }

    if tid > 0:
        from .services import get_or_create_app_config

        token = (get_or_create_app_config().bot_token or "").strip()
        if token:
            data = _bot_profile_photo_bytes(token, tid)
            if data and not _is_svg_payload(_guess_content_type("", data), data):
                out["bot_api"] = f"ok:{len(data)}"
            elif data:
                out["bot_api"] = "svg_only"
            else:
                out["bot_api"] = "empty"
        else:
            out["bot_api"] = "no_bot_token"

    if tid > 0 or handle:
        from .telethon_gifts import app_user_profile_photo_bytes

        payload = app_user_profile_photo_bytes(tid, username=handle or None)
        if payload:
            out["telethon"] = f"ok:{len(payload[0])}"
        else:
            out["telethon"] = "empty"

    frag_raw = _fragment_recipient_photo_url_raw(handle)
    if frag_raw and (frag_raw.startswith("http://") or frag_raw.startswith("https://")):
        data = _download_url(frag_raw)
        if data:
            out["fragment_https"] = f"ok:{len(data)}"
        else:
            out["fragment_https"] = "fetch_failed"
    elif frag_raw and is_inline_placeholder_photo_url(frag_raw):
        decoded = decode_inline_photo_data_url(frag_raw)
        if decoded:
            out["fragment_data_svg"] = f"ok:{len(decoded[0])}"
        else:
            out["fragment_data_svg"] = "decode_failed"
    else:
        out["fragment_https"] = "empty"

    url = _http_photo_source_url(source_url)
    if url:
        data = _download_url(url)
        if data:
            out["initdata_url"] = f"ok:{len(data)}"
        else:
            out["initdata_url"] = "fetch_failed"
    raw_src = (source_url or "").strip()
    if is_inline_placeholder_photo_url(raw_src):
        decoded = decode_inline_photo_data_url(raw_src)
        if decoded:
            out["initdata_data_svg"] = f"ok:{len(decoded[0])}"
        else:
            out["initdata_data_svg"] = "decode_failed"
    return out


def _bytes_fingerprint(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()[:32]