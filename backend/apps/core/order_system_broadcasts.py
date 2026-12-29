"""Fixed Telegram system messages for unpaid-order reminder and auto-cancel."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from django.db import transaction
from django.utils import timezone
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

from .broadcast_i18n import normalize_locale, open_starpay_reply_markup
from .broadcast_send import is_bot_block_error, send_broadcast_text
from .models import BuyOrder, User
from .system_broadcast_runtime import (
    get_system_broadcast_message,
    record_system_broadcast_delivery,
    render_system_broadcast_text,
    system_reply_markup,
)
from .services import get_or_create_app_config, order_pending_ttl_minutes

logger = logging.getLogger(__name__)

META_UNPAID_REMINDER_SENT = "system_unpaid_reminder_sent_at"
META_COMPLETED_NOTICE_SENT = "system_order_completed_sent_at"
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


def is_order_completed_notice_eligible(order: BuyOrder) -> bool:
    """Only real completed buy orders — never dry-run."""
    return order.status == BuyOrder.STATUS_COMPLETED and not order.dry_run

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
            "💳 Your order <b>№{number}</b> is still waiting for payment.\n\n"
            "Open the app to finish checkout, we'll hold it a little longer."
        ),
        "ru": (
            "💳 Заказ <b>№{number}</b> ещё ждёт оплату.\n\n"
            "Откройте приложение и завершите оплату, немного времени ещё есть."
        ),
        "uz": (
            "💳 <b>№{number}</b> buyurtmangiz hali to‘lovni kutmoqda.\n\n"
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
            "payment didn't arrive in time. ⏱️\n\n"
            "You can place a new order anytime in the app."
        ),
        "ru": (
            "Заказ <b>№{number}</b> автоматически отменён, оплата не поступила вовремя. ⏱️\n\n"
            "Новый заказ можно оформить в приложении в любой момент."
        ),
        "uz": (
            "<b>№{number}</b> buyurtma avtomatik bekor qilindi, to‘lov o‘z vaqtida kelmadi. ⏱️\n\n"
            "Ilovada istalgan vaqtda yangi buyurtma berishingiz mumkin."
        ),
    },
)

SYSTEM_ORDER_COMPLETED = SystemBroadcastCopy(
    slug="order_completed",
    title=str(_("Order completed")),
    texts={
        "en": (
            "✅ Your order <b>№{number}</b> has been completed.\n\n"
            "You can view the details anytime in the app."
        ),
        "ru": (
            "✅ Заказ <b>№{number}</b> выполнен.\n\n"
            "Посмотреть детали можно в приложении в любой момент."
        ),
        "uz": (
            "✅ <b>№{number}</b> buyurtma bajarildi.\n\n"
            "Tafsilotlarni ilovada istalgan vaqtda ko‘rishingiz mumkin."
        ),
    },
)

SYSTEM_BROADCASTS: tuple[SystemBroadcastCopy, ...] = (
    SYSTEM_UNPAID_REMINDER,
    SYSTEM_AUTO_CANCEL,
    SYSTEM_ORDER_COMPLETED,
)


def _admin_preview_body(raw: str) -> str:
    """Render Telegram HTML preview with a visible gap between headline and help lines."""
    text = (raw or "").replace("{number}", "12345")
    if "\n\n" in text:
        head, tail = text.split("\n\n", 1)
        return format_html("{}<br><br>{}", escape(head), escape(tail))
    return escape(text)


def system_broadcast_admin_html(copy: SystemBroadcastCopy) -> str:
    blocks = []
    for loc in ("en", "ru", "uz"):
        raw = copy.texts.get(loc) or ""
        blocks.append(
            format_html(
                "<p style=\"margin:0 0 8px\"><strong>{}</strong><br>{}</p>",
                loc.upper(),
                _admin_preview_body(raw),
            )
        )
    return mark_safe("".join(blocks))


def system_broadcast_timing_help_text(*, ttl_minutes: int) -> str:
    half = max(1, ttl_minutes // 2)
    return _(
        "Runs automatically via the bot. Unpaid reminder only for orders in status "
        "“pending_payment”, once, at half of the pending order TTL (%(half)s min when TTL "
        "is %(ttl)s min). Auto-cancel notice only when status is “cancelled” and "
        "cancel_reason is “pending_ttl_expired” (TTL job), never for manual/admin cancel. "
        "Order completed notice once when status becomes “completed” (non-dry-run)."
    ) % {"half": half, "ttl": ttl_minutes}


def _bot_send_system_message(
    *,
    user: User,
    system_key: str,
    text: str,
    page_key: str,
    buy_order: BuyOrder | None = None,
) -> bool:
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
    db_message = get_system_broadcast_message(system_key)
    reply_markup = (
        system_reply_markup(db_message, locale=locale)
        if db_message
        else open_starpay_reply_markup(locale, page_key=page_key)
    )
    ok = False
    err = ""
    try:
        send_broadcast_text(
            token=token,
            chat_id=int(user.telegram_id),
            text=text,
            parse_mode="HTML",
            reply_markup=reply_markup,
        )
        ok = True
    except Exception as exc:  # noqa: BLE001
        err = str(exc)[:200]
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
                err,
            )
    if db_message:
        record_system_broadcast_delivery(
            message=db_message,
            user=user,
            ok=ok,
            buy_order=buy_order,
            error_detail=err,
        )
    return ok


def _render_order_system_text(copy: SystemBroadcastCopy, *, order: BuyOrder) -> str:
    user = order.user
    db_message = get_system_broadcast_message(copy.slug)
    if db_message:
        return render_system_broadcast_text(
            db_message,
            locale=user.locale,
            number=order.number,
        )
    return copy.render(locale=user.locale, number=order.number)


def send_unpaid_order_reminder(*, order: BuyOrder) -> bool:
    if not is_order_unpaid_reminder_eligible(order):
        return False
    user = order.user
    text = _render_order_system_text(SYSTEM_UNPAID_REMINDER, order=order)
    return _bot_send_system_message(
        user=user,
        system_key=SYSTEM_UNPAID_REMINDER.slug,
        text=text,
        page_key="orders",
        buy_order=order,
    )


def send_auto_cancelled_order_notice(*, order: BuyOrder) -> bool:
    if not is_ttl_auto_cancel_notice_eligible(order):
        return False
    user = order.user
    text = _render_order_system_text(SYSTEM_AUTO_CANCEL, order=order)
    return _bot_send_system_message(
        user=user,
        system_key=SYSTEM_AUTO_CANCEL.slug,
        text=text,
        page_key="stars",
        buy_order=order,
    )


def send_completed_order_notice(*, order_id: str) -> bool:
    """Send order-completed DM to the buyer at most once per order."""
    with transaction.atomic():
        locked = (
            BuyOrder.objects.select_for_update(of=("self",))
            .select_related("user")
            .filter(id=order_id, status=BuyOrder.STATUS_COMPLETED, dry_run=False)
            .first()
        )
        if not locked or not is_order_completed_notice_eligible(locked):
            return False
        meta = dict(locked.metadata or {})
        if meta.get(META_COMPLETED_NOTICE_SENT):
            return False
        meta[META_COMPLETED_NOTICE_SENT] = timezone.now().isoformat()
        locked.metadata = meta
        locked.save(update_fields=["metadata", "updated_at"])
    text = _render_order_system_text(SYSTEM_ORDER_COMPLETED, order=locked)
    return _bot_send_system_message(
        user=locked.user,
        system_key=SYSTEM_ORDER_COMPLETED.slug,
        text=text,
        page_key="orders",
        buy_order=locked,
    )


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