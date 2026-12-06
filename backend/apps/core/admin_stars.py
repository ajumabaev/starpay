"""Admin HTML for Telegram Stars amounts (same mark as Mini App StarsMark)."""

from __future__ import annotations

from typing import Any

from django.templatetags.static import static
from django.utils.html import format_html
from django.utils.safestring import SafeString

from .decimal_fmt import format_stars_amount


def stars_amount_html(amount: Any, *, size: int = 14) -> SafeString:
    """Render ``★ amount`` with the market frontend Telegram star icon."""
    return format_html(
        '<span style="display:inline-flex;align-items:center;gap:4px;white-space:nowrap">'
        '<img src="{}" alt="" width="{}" height="{}" '
        'style="display:block;flex-shrink:0" loading="lazy" />'
        '<span style="font-variant-numeric:tabular-nums">{}</span>'
        "</span>",
        static("core/img/telegram-star.svg"),
        size,
        size,
        format_stars_amount(amount),
    )
