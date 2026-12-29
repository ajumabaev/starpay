"""Apply live Telegram user snapshots onto our User rows.

Telegram omits ``username`` (and sometimes last_name) when cleared. Callers that
have a full TG user object must treat missing keys as empty strings — never as
"leave DB unchanged", or stale handles stick forever.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any, Mapping

from django.core.cache import cache

from .exceptions import ClientError
from .telegram_auth import verify_telegram_webapp_init_data

logger = logging.getLogger(__name__)

_PROFILE_SYNC_CACHE_PREFIX = "core:tg_profile_sync:v1:"
# Same Mini App initData is reused for the session; skip HMAC + save spam.
_PROFILE_SYNC_TTL_SECONDS = 120


def normalize_telegram_username(value: str | None) -> str:
    return (value or "").lstrip("@").strip()[:32]


def normalize_locale(value: str | None) -> str:
    raw = (value or "").strip().lower().replace("_", "-")
    primary = raw.split("-", 1)[0] if raw else "en"
    return primary if primary in {"en", "ru", "uz"} else "en"


def snapshot_from_tg_user(tg_user: Mapping[str, Any]) -> dict[str, str]:
    """Authoritative profile fields from a full Telegram user object."""
    return {
        "first_name": (tg_user.get("first_name") or "")[:150],
        "last_name": (tg_user.get("last_name") or "")[:150],
        "telegram_username": normalize_telegram_username(tg_user.get("username")),
    }


def apply_telegram_profile(
    user,
    *,
    first_name: str | None = None,
    last_name: str | None = None,
    telegram_username: str | None = None,
    locale: str | None = None,
    timezone_name: str | None = None,
) -> list[str]:
    """Patch mutable TG fields. ``None`` = leave unchanged; ``""`` = clear.

    Never touches Django ``username`` / ``first_name`` / ``last_name``.
    Locale is sticky once set (Telegram ``language_code`` must not overwrite).
    """
    updated: list[str] = []
    if first_name is not None:
        fn = (first_name or "")[:150]
        if fn != (user.telegram_first_name or ""):
            user.telegram_first_name = fn
            updated.append("telegram_first_name")
    if last_name is not None:
        ln = (last_name or "")[:150]
        if ln != (user.telegram_last_name or ""):
            user.telegram_last_name = ln
            updated.append("telegram_last_name")
    if telegram_username is not None:
        handle = normalize_telegram_username(telegram_username)
        if handle != (user.telegram_username or ""):
            user.telegram_username = handle
            updated.append("telegram_username")
    if locale:
        loc = normalize_locale(locale)
        current = (user.locale or "").strip()
        if not current and loc:
            user.locale = loc
            updated.append("locale")
    if timezone_name:
        tz = timezone_name.strip()[:64]
        if tz and tz != (user.timezone or ""):
            from .currency_detect import auto_currency_upgrade

            new_currency = auto_currency_upgrade(
                previous_timezone=user.timezone,
                previous_currency=user.preferred_currency,
                new_timezone=tz,
            )
            user.timezone = tz
            updated.append("timezone")
            if new_currency:
                user.preferred_currency = new_currency
                updated.append("preferred_currency")
    return updated


def apply_tg_user_snapshot(
    user,
    tg_user: Mapping[str, Any],
    *,
    locale: str | None = None,
    timezone_name: str | None = None,
) -> list[str]:
    """Apply a full Telegram user dict (missing username → clear in DB)."""
    snap = snapshot_from_tg_user(tg_user)
    updated = apply_telegram_profile(
        user,
        first_name=snap["first_name"],
        last_name=snap["last_name"],
        telegram_username=snap["telegram_username"],
        locale=locale,
        timezone_name=timezone_name,
    )
    from .user_profile_photo import maybe_schedule_profile_photo_sync

    maybe_schedule_profile_photo_sync(user, tg_user)
    if any(field in updated for field in ("telegram_first_name", "telegram_last_name", "telegram_username")):
        from .event_bus import schedule_ops_customer_changed

        schedule_ops_customer_changed(user.id)
    return updated


def maybe_sync_user_from_init_data(request, user) -> None:
    """Refresh profile from Mini App initData (throttled per identical payload)."""
    init_data = (request.headers.get("X-Telegram-Init-Data") or "").strip()
    if not init_data or not user.telegram_id:
        return

    digest = hashlib.sha256(init_data.encode("utf-8")).hexdigest()[:40]
    cache_key = f"{_PROFILE_SYNC_CACHE_PREFIX}{user.id}"
    try:
        tg_user = verify_telegram_webapp_init_data(init_data)
    except ClientError:
        return
    if int(tg_user["id"]) != int(user.telegram_id):
        return

    from .user_profile_photo import (
        maybe_refresh_profile_photo_from_fragment,
        reconcile_profile_photo_with_initdata,
    )

    reconcile_profile_photo_with_initdata(user, tg_user.get("photo_url"))

    if cache.get(cache_key) == digest:
        maybe_refresh_profile_photo_from_fragment(user)
        return

    updated = apply_tg_user_snapshot(user, tg_user)
    if updated:
        user.save(update_fields=updated)
        logger.info(
            "tg_profile_synced user=%s fields=%s username=%r",
            user.id,
            ",".join(updated),
            user.telegram_username or "",
        )
    cache.set(cache_key, digest, _PROFILE_SYNC_TTL_SECONDS)
    maybe_refresh_profile_photo_from_fragment(user)
