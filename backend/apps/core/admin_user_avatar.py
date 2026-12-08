"""Admin UI avatars — letter fallback matches frontend ``UserAvatar``."""

from __future__ import annotations

from django.utils.html import format_html

from .user_profile_photo import user_avatar_public_url, user_avatar_thumb_public_url


def user_avatar_display_name(user) -> str:
    first = (getattr(user, "telegram_first_name", None) or "").strip()
    last = (getattr(user, "telegram_last_name", None) or "").strip()
    full = f"{first} {last}".strip()
    if full:
        return full
    raw = (getattr(user, "telegram_username", None) or "").strip().lstrip("@")
    if raw:
        return raw
    return "User"


def user_avatar_initial(user) -> str:
    ch = user_avatar_display_name(user).strip()[:1].upper()
    return ch if ch else "U"


def admin_user_avatar_html(user, *, size: int = 32) -> str:
    """Rounded avatar: stored photo when available, else letter on themed chip."""
    initial = user_avatar_initial(user)
    size_class = "starpay-user-avatar--sm" if size <= 40 else "starpay-user-avatar--lg"

    if size <= 48:
        src = user_avatar_thumb_public_url(user)
    else:
        src = user_avatar_public_url(user)

    if not src:
        return format_html(
            '<span class="starpay-user-avatar {}" style="width:{}px;height:{}px">'
            '<span class="starpay-user-avatar__letter {}">{}</span>'
            "</span>",
            size_class,
            size,
            size,
            size_class,
            initial,
        )

    return format_html(
        '<span class="starpay-user-avatar {}" style="width:{}px;height:{}px">'
        '<span class="starpay-user-avatar__letter {}">{}</span>'
        '<img src="{}" alt="" loading="lazy" class="starpay-user-avatar__img" '
        "onerror=\"this.style.display='none'\" />"
        "</span>",
        size_class,
        size,
        size,
        size_class,
        initial,
        src,
    )