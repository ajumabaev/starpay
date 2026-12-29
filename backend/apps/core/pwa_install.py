"""First-touch PWA install attribution. Shown only in StarPay admin."""

from __future__ import annotations

from datetime import timedelta
import logging
import re
from typing import Any

from django.db import transaction
from django.utils import timezone

from .models import User

logger = logging.getLogger(__name__)

_SOURCE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_PLATFORMS = frozenset({"ios", "android", "windows", "macos", "linux", "web"})
_CHANNELS = frozenset({"mini_app", "pwa", "browser"})
_CHANNEL_STAMP = {
    "mini_app": "last_miniapp_at",
    "pwa": "last_pwa_at",
    "browser": "last_browser_at",
}
_CHANNEL_REFRESH = 15 * 60
PWA_ACTIVE_WINDOW_DAYS = 30


def is_pwa_recently_active(user: User, *, days: int = PWA_ACTIVE_WINDOW_DAYS) -> bool:
    """True when the user installed or opened the PWA within the activity window."""
    timestamps = [
        dt
        for dt in (getattr(user, "last_pwa_at", None), getattr(user, "pwa_installed_at", None))
        if dt is not None
    ]
    if not timestamps:
        return False
    return (timezone.now() - max(timestamps)) < timedelta(days=days)


def normalize_pwa_install_source(raw: str | None) -> str:
    value = (raw or "").strip().lower()[:64]
    if not value or not _SOURCE_RE.fullmatch(value):
        return ""
    return value


def normalize_pwa_install_platform(raw: str | None) -> str:
    value = (raw or "").strip().lower()[:16]
    return value if value in _PLATFORMS else "web"


def record_pwa_install(user: User, *, source: str = "", platform: str = "") -> dict[str, Any]:
    """Write-once: first install wins, later reports do not change source or platform."""
    clean_source = normalize_pwa_install_source(source)
    clean_platform = normalize_pwa_install_platform(platform)
    with transaction.atomic():
        locked = User.objects.select_for_update().filter(id=user.id).first()
        if locked is None:
            return {"recorded": False, "already": False}
        if locked.pwa_installed_at is not None:
            return {
                "recorded": False,
                "already": True,
                "source": locked.pwa_install_source or "",
                "platform": locked.pwa_install_platform or "",
            }
        now = timezone.now()
        locked.pwa_installed_at = now
        locked.pwa_install_source = clean_source
        locked.pwa_install_platform = clean_platform
        locked.save(update_fields=["pwa_installed_at", "pwa_install_source", "pwa_install_platform"])
    user.pwa_installed_at = now
    user.pwa_install_source = clean_source
    user.pwa_install_platform = clean_platform
    logger.info(
        "pwa_install_recorded user=%s source=%s platform=%s",
        user.id,
        clean_source or "-",
        clean_platform,
    )
    return {
        "recorded": True,
        "already": False,
        "source": clean_source,
        "platform": clean_platform,
    }


def record_client_channel(user: User, *, channel: str) -> dict[str, Any]:
    """Remember the surface the user opened. Same channel is refreshed at most every 15 minutes."""
    clean = (channel or "").strip().lower()
    if clean not in _CHANNELS:
        return {"recorded": False, "channel": ""}
    stamp_field = _CHANNEL_STAMP[clean]
    now = timezone.now()
    with transaction.atomic():
        locked = User.objects.select_for_update().filter(id=user.id).first()
        if locked is None:
            return {"recorded": False, "channel": clean}
        previous_at = locked.last_client_channel_at
        same = (locked.last_client_channel or "") == clean
        if (
            same
            and previous_at is not None
            and (now - previous_at).total_seconds() < _CHANNEL_REFRESH
        ):
            return {"recorded": False, "channel": clean, "already": True}
        locked.last_client_channel = clean
        locked.last_client_channel_at = now
        setattr(locked, stamp_field, now)
        locked.save(update_fields=["last_client_channel", "last_client_channel_at", stamp_field])
    user.last_client_channel = clean
    user.last_client_channel_at = now
    setattr(user, stamp_field, now)
    logger.info("client_channel_recorded user=%s channel=%s", user.id, clean)
    return {"recorded": True, "channel": clean, "already": False}
