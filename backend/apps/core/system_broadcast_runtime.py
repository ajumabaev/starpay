"""Resolve and render synced system BroadcastMessage rows."""

from __future__ import annotations

from typing import Any

from .broadcast_i18n import message_texts, open_starpay_reply_markup, pick_locale_text
from .models import BroadcastMessage, SystemBroadcastDelivery, User


def get_system_broadcast_message(system_key: str) -> BroadcastMessage | None:
    return (
        BroadcastMessage.objects.filter(
            message_kind=BroadcastMessage.KIND_SYSTEM,
            system_key=system_key,
            is_active=True,
        )
        .prefetch_related("buttons")
        .first()
    )


def render_system_broadcast_text(
    message: BroadcastMessage,
    *,
    locale: str | None,
    **fmt: Any,
) -> str:
    template = pick_locale_text(message_texts(message), locale)
    if not template:
        return ""
    if fmt:
        return template.format(**fmt)
    return template


def system_reply_markup(message: BroadcastMessage, *, locale: str | None):
    page_key = (message.webapp_page_key or "home").strip() or "home"
    return open_starpay_reply_markup(locale, page_key=page_key)


def record_system_broadcast_delivery(
    *,
    message: BroadcastMessage,
    user: User,
    ok: bool,
    buy_order=None,
    error_detail: str = "",
) -> SystemBroadcastDelivery:
    return SystemBroadcastDelivery.objects.create(
        message=message,
        user=user,
        buy_order=buy_order,
        status=SystemBroadcastDelivery.STATUS_SENT if ok else SystemBroadcastDelivery.STATUS_FAILED,
        error_detail=(error_detail or "")[:255],
    )