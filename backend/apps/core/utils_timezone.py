"""Timezone helpers for request-scoped admin display."""

from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings

SESSION_TIMEZONE_KEY = "django_timezone"

LANGUAGE_REGION_TIMEZONES = {
    "uz": "Asia/Tashkent",
    "uz-uz": "Asia/Tashkent",
    "ru": "Europe/Moscow",
    "ru-ru": "Europe/Moscow",
}


def is_valid_iana_timezone(name: str) -> bool:
    if not name or not name.strip():
        return False
    try:
        ZoneInfo(name.strip())
    except ZoneInfoNotFoundError:
        return False
    return True


def get_user_timezone_name(user) -> str:
    if getattr(user, "is_authenticated", False):
        tz_name = (getattr(user, "timezone", None) or "").strip()
        if tz_name and is_valid_iana_timezone(tz_name):
            return tz_name
    return ""


def resolve_timezone_header(meta: dict) -> str | None:
    for key in ("HTTP_SEC_CH_TIMEZONE", "HTTP_TIMEZONE"):
        value = (meta.get(key) or "").strip()
        if is_valid_iana_timezone(value):
            return value
    return None


def resolve_accept_language_timezone(header: str) -> str | None:
    if not header:
        return None
    for part in header.split(","):
        token = part.split(";")[0].strip().lower()
        if not token:
            continue
        if token in LANGUAGE_REGION_TIMEZONES:
            return LANGUAGE_REGION_TIMEZONES[token]
        primary = token.split("-")[0]
        if primary in LANGUAGE_REGION_TIMEZONES:
            return LANGUAGE_REGION_TIMEZONES[primary]
    return None


def resolve_request_timezone_name(request) -> str:
    if hasattr(request, "session"):
        session_tz = (request.session.get(SESSION_TIMEZONE_KEY) or "").strip()
        if is_valid_iana_timezone(session_tz):
            return session_tz

    user_tz = get_user_timezone_name(getattr(request, "user", None))
    if user_tz:
        return user_tz

    header_tz = resolve_timezone_header(request.META)
    if header_tz:
        return header_tz

    accept_lang_tz = resolve_accept_language_timezone(request.META.get("HTTP_ACCEPT_LANGUAGE", ""))
    if accept_lang_tz:
        return accept_lang_tz

    return settings.TIME_ZONE


def resolve_request_timezone(request):
    try:
        return ZoneInfo(resolve_request_timezone_name(request))
    except ZoneInfoNotFoundError:
        return ZoneInfo(settings.TIME_ZONE)
