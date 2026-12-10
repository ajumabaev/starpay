"""Fixed Telegram system messages for unpaid-order reminder and auto-cancel."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from django.db import transaction
from django.utils import timezone
from django.utils.html import format_html, format_html_escape
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

from .broadcast_i18n import normalize_locale, open_starpay_reply_markup
from .broadcast_send import is_bot_block_error, send_broadcast_text
from .models import BuyOrder, User
from .services import get_or_create_app_config, order_pending_ttl_minutes

logger = logging.getLogger(__name__)

META_UNPAID_REMINDER_SENT = "system_unpaid_reminder_sent_at"
CANCEL_REASON_TTL = "pending_ttl_expired"
CANCEL_REASON_USER = "user_cancelled"
CANCEL_REASON_ADMIN = "admin_cancelled"


def is_order_unpaid_reminder_eligible(order: BuyOrder) -> bool:
    """Only buy orders waiting for checkout (not paid, fulfilling, cancelled, etc.)."""
    return order.status == BuyOrder.STATUS_PENDING_PAYMENT


def is_ttl_auto_cancel_notice_eligible(order: BuyOrder) -> bool:
    """Only orders auto-expired by pending TTL — not user/admin/manual cancel."""
    if order.status != BuyOrder.STATUS_CANCELLED:
        return False
    meta = order.metadata if isinstance(order.metadata, dict) else {}
    return str(meta.get("cancel_reason") or "") == CANCEL_REASON_TTL

@dataclass(frozen=True)
class SystemBroadcastCopy:
    slug: str
    title: str
    texts: dict[str, str]

    def render(self, *, locale: str | None, number: int) -> str:
        loc = normalize_locale(locale)
        template = (self.texts.get(loc) or self.texts.get("en") or "").strip()
        if not template:
            return ""
        return template.format(number=number)


SYSTEM_UNPAID_REMINDER = SystemBroadcastCopy(
    slug="order_unpaid_reminder",
    title=str(_("Unpaid order reminder")),
    texts={
        "en": (
            "💳 Your order <b>№{number}</b> is still waiting for payment. "
            "Open the app to finish checkout, we'll hold it a little longer."
        ),
        "ru": (
            "💳 Заказ <b>№{number}</b> ещё ждёт оплату. "
            "Откройте приложение и завершите оплату, немного времени ещё есть."
        ),
        "uz": (
            "💳 <b>№{number}</b> buyurtmangiz hali to‘lovni kutmoqda. "
            "Ilovani oching va to‘lovni yakunlang, biroz vaqt bor."
        ),
    },
)

SYSTEM_AUTO_CANCEL = SystemBroadcastCopy(
    slug="order_auto_cancelled",
    title=str(_("Order auto-cancelled")),
    texts={
        "en": (
            "Your order <b>№{number}</b> was cancelled automatically, "
            "payment didn't arrive in time. ⏱️ You can place a new order anytime in the app."
        ),
        "ru": (
            "Заказ <b>№{number}</b> автоматически отменён, оплата не поступила вовремя. ⏱️ "
            "Новый заказ можно оформить в приложении в любой момент."
        ),
        "uz": (
            "<b>№{number}</b> buyurtma avtomatik bekor qilindi, to‘lov o‘z vaqtida kelmadi. ⏱️ "
            "Ilovada istalgan vaqtda yangi buyurtma berishingiz mumkin."
        ),
    },
)

SYSTEM_BROADCASTS: tuple[SystemBroadcastCopy, ...] = (
    SYSTEM_UNPAID_REMINDER,
    SYSTEM_AUTO_CANCEL,
)


def system_broadcast_admin_html(copy: SystemBroadcastCopy) -> str:
    blocks = []
    for loc in ("en", "ru", "uz"):
        raw = (copy.texts.get(loc) or "").replace("{number}", "12345")
        blocks.append(
            format_html(
                "<p style=\"margin:0 0 8px\"><strong>{}</strong><br>{}</p>",
                loc.upper(),
                format_html_escape(raw),
            )
        )
    return mark_safe("".join(blocks))


def system_broadcast_timing_help_text(*, ttl_minutes: int) -> str:
    half = max(1, ttl_minutes // 2)
    return _(
        "Runs automatically via the bot. Unpaid reminder only for orders in status "
        "“pending_payment”, once, at half of the pending order TTL (%(half)s min when TTL "
        "is %(ttl)s min). Auto-cancel notice only when status is “cancelled” and "
        "cancel_reason is “pending_ttl_expired” (TTL job), never for manual/admin cancel."
    ) % {"half": half, "ttl": ttl_minutes}


def _bot_send_text(*, user: User, text: str, page_key: str) -> bool:
    if not user.telegram_id:
        return False
    if not (text or "").strip():
        return False
    cfg = get_or_create_app_config()
    if not cfg.is_runnable():
        return False
    token = cfg.bot_token
    if not token:
        return False
    locale = user.locale
    try:
        send_broadcast_text(
            token=token,
            chat_id=int(user.telegram_id),
            text=text,
            parse_mode="HTML",
            reply_markup=open_starpay_reply_markup(locale, page_key=page_key),
        )
        return True
    except Exception as exc:  # noqa: BLE001
        if is_bot_block_error(exc):
            logger.info(
                "order_system_broadcast_blocked user=%s tg=%s",
                user.pk,
                user.telegram_id,
            )
        else:
            logger.warning(
                "order_system_broadcast_failed user=%s tg=%s err=%s",
                user.pk,
                user.telegram_id,
                str(exc)[:200],
            )
        return False


def send_unpaid_order_reminder(*, order: BuyOrder) -> bool:
    if not is_order_unpaid_reminder_eligible(order):
        return False
    user = order.user
    text = SYSTEM_UNPAID_REMINDER.render(locale=user.locale, number=order.number)
    return _bot_send_text(user=user, text=text, page_key="orders")


def send_auto_cancelled_order_notice(*, order: BuyOrder) -> bool:
    if not is_ttl_auto_cancel_notice_eligible(order):
        return False
    user = order.user
    text = SYSTEM_AUTO_CANCEL.render(locale=user.locale, number=order.number)
    return _bot_send_text(user=user, text=text, page_key="stars")


def process_pending_order_payment_reminders(*, limit: int = 100) -> dict[str, Any]:
    """Send mid-TTL payment nudge (TTL / 2) once per order."""
    from datetime import timedelta

    cfg = get_or_create_app_config()
    ttl = order_pending_ttl_minutes(cfg)
    half_min = max(1, ttl // 2)
    now = timezone.now()
    remind_cutoff = now - timedelta(minutes=half_min)
    expire_cutoff = now - timedelta(minutes=ttl)

    qs = (
        BuyOrder.objects.filter(
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            created_at__lte=remind_cutoff,
            created_at__gt=expire_cutoff,
        )
        .select_related("user")
        .order_by("created_at")
        .values_list("id", flat=True)[:limit]
    )
    sent = 0
    for order_id in list(qs):
        with transaction.atomic():
            order = (
                BuyOrder.objects.select_for_update(of=("self",))
                .select_related("user")
                .filter(
                    id=order_id,
                    status=BuyOrder.STATUS_PENDING_PAYMENT,
                )
                .first()
            )
            if not order or not is_order_unpaid_reminder_eligible(order):
                continue
            meta = dict(order.metadata or {})
            if meta.get(META_UNPAID_REMINDER_SENT):
                continue
            if order.created_at > remind_cutoff or order.created_at <= expire_cutoff:
                continue

            ok = send_unpaid_order_reminder(order=order)
            meta[META_UNPAID_REMINDER_SENT] = timezone.now().isoformat()
            order.metadata = meta
            order.save(update_fields=["metadata", "updated_at"])
            if ok:
                sent += 1
    return {"reminders_sent": sent, "ttl_minutes": ttl, "remind_after_minutes": half_min}


def schedule_auto_cancel_notice(*, order_id: str) -> None:
    def _send() -> None:
        order = BuyOrder.objects.select_related("user").filter(id=order_id).first()
        if not order or not is_ttl_auto_cancel_notice_eligible(order):
            return
        send_auto_cancelled_order_notice(order=order)

    transaction.on_commit(_send)