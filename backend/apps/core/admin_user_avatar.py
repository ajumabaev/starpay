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
    """Rounded avatar: stored photo when available, else letter on dark chip."""
    initial = user_avatar_initial(user)
    font_class = "text-xs" if size <= 40 else "text-sm"
    letter = format_html(
        '<span class="absolute inset-0 inline-flex items-center justify-center rounded-full '
        'bg-[#2a2a2c] font-semibold text-[#a0a0a0] {}">{}</span>',
        font_class,
        initial,
    )

    if size <= 48:
        src = user_avatar_thumb_public_url(user)
    else:
        src = user_avatar_public_url(user)

    shell_class = (
        "relative inline-flex shrink-0 overflow-hidden rounded-full bg-[#2a2a2c]"
    )

    if not src:
        return format_html(
            '<span class="{}" style="width:{}px;height:{}px">{}</span>',
            shell_class,
            size,
            size,
            letter,
        )

    return format_html(
        '<span class="{}" style="width:{}px;height:{}px">'
        "{}"
        '<img src="{}" alt="" loading="lazy" '
        'class="absolute inset-0 h-full w-full rounded-full bg-[#2a2a2c] object-cover" '
        "onerror=\"this.style.display='none'\" />"
        "</span>",
        shell_class,
        size,
        size,
        letter,
        src,
    )