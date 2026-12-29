"""Successful-order Telegram notifications to an admin-configured group/channel.

Only catalog BuyOrders (Stars / Premium) — never SubscriptionOrder, withdrawals,
or other ledger events. Separate from ops_alerts (DM username for failures).
Messages are always Russian; timestamps use Asia/Tashkent.
"""

from __future__ import annotations

import logging
import re
from datetime import timezone as dt_timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from django.db import transaction
from django.utils import timezone

from .models import AppConfigSingleton, BuyOrder, Payment
from .telegram_channel import resolve_telegram_chat_id

logger = logging.getLogger(__name__)

TG_API = "https://api.telegram.org"
TASHKENT = ZoneInfo("Asia/Tashkent")
_ADMIN_STATUSES = frozenset({"administrator", "creator"})
_CHAT_TYPES = frozenset({"group", "supergroup", "channel"})
_STATUS_OK_PREFIX = "ok:"
# Notify only these BuyOrder product types (subscription plans use SubscriptionOrder).
_NOTIFY_PRODUCTS = frozenset({"stars", "premium", "gifts", "nft"})


def normalize_order_notify_chat(value: str | None) -> str:
    """Normalize admin input to a stable cache key / API chat_id string."""
    raw = (value or "").strip()
    if not raw:
        return ""
    resolved = resolve_telegram_chat_id(raw)
    if resolved:
        return resolved
    # Bare numeric id (with or without leading -).
    if re.fullmatch(r"-?\d{5,20}", raw):
        return raw
    return raw[:128]


def clear_order_notify_binding(cfg: AppConfigSingleton) -> None:
    cfg.order_notify_chat_id = None
    cfg.order_notify_resolved_for = ""
    cfg.order_notify_status = ""


def order_notify_is_ok(status: str | None) -> bool:
    return str(status or "").startswith(_STATUS_OK_PREFIX)


def _tg_api(token: str, method: str, payload: dict[str, Any]) -> dict[str, Any]:
    with httpx.Client(timeout=15.0) as client:
        response = client.post(f"{TG_API}/bot{token}/{method}", json=payload)
        data = response.json()
    if not data.get("ok"):
        raise RuntimeError(str(data.get("description") or f"Telegram {method} failed"))
    result = data.get("result")
    return result if isinstance(result, dict) else {"value": result}


def _member_can_post(*, chat_type: str, member: dict[str, Any]) -> bool:
    status = str(member.get("status") or "").strip()
    if status not in _ADMIN_STATUSES:
        return False
    if status == "creator":
        return True
    # Channels require explicit post permission; groups: admin implies send unless denied.
    can_post = member.get("can_post_messages")
    if chat_type == "channel":
        return can_post is True
    if can_post is False:
        return False
    return True


def verify_order_notify_chat(
    cfg: AppConfigSingleton | None = None,
    *,
    persist: bool = True,
) -> dict[str, Any]:
    """Validate bot is admin with write rights in the configured chat; persist status."""
    from .services import get_or_create_app_config

    cfg = cfg or get_or_create_app_config()
    chat_key = normalize_order_notify_chat(cfg.order_notify_chat)
    cfg.order_notify_chat = chat_key

    def _fail(reason: str) -> dict[str, Any]:
        if persist:
            with transaction.atomic():
                locked = (
                    AppConfigSingleton.objects.select_for_update()
                    .filter(pk=cfg.pk)
                    .first()
                )
                if locked is not None:
                    locked.order_notify_chat = chat_key
                    locked.order_notify_chat_id = None
                    locked.order_notify_resolved_for = ""
                    locked.order_notify_status = reason[:200]
                    locked.save(
                        update_fields=[
                            "order_notify_chat",
                            "order_notify_chat_id",
                            "order_notify_resolved_for",
                            "order_notify_status",
                            "updated_at",
                        ]
                    )
        return {"ok": False, "reason": reason}

    if not chat_key:
        return _fail("Not set — order notifications disabled")

    token = (cfg.bot_token or "").strip()
    if not token:
        return _fail("No bot token")

    try:
        me = _tg_api(token, "getMe", {})
        bot_id = int(me.get("id") or 0)
        if bot_id <= 0:
            return _fail("getMe failed — invalid bot")
    except Exception as exc:  # noqa: BLE001
        logger.warning("order_notify getMe failed: %s", exc)
        return _fail(f"getMe failed: {str(exc)[:120]}")

    try:
        chat = _tg_api(token, "getChat", {"chat_id": chat_key})
    except Exception as exc:  # noqa: BLE001
        logger.warning("order_notify getChat failed (%s): %s", chat_key, exc)
        return _fail(f"Chat not found / bot not in chat: {str(exc)[:100]}")

    chat_type = str(chat.get("type") or "").strip()
    if chat_type not in _CHAT_TYPES:
        return _fail(f"Unsupported chat type: {chat_type or '—'}")

    try:
        chat_id = int(chat["id"])
    except (KeyError, TypeError, ValueError):
        return _fail("Chat id missing from getChat")

    try:
        member = _tg_api(token, "getChatMember", {"chat_id": chat_id, "user_id": bot_id})
    except Exception as exc:  # noqa: BLE001
        logger.warning("order_notify getChatMember failed: %s", exc)
        return _fail(f"Cannot check bot membership: {str(exc)[:100]}")

    status = str(member.get("status") or "").strip()
    if status in {"left", "kicked"}:
        return _fail("Bot is not in the chat")
    if status not in _ADMIN_STATUSES:
        return _fail(f"Bot is not admin (status: {status or '—'})")
    if not _member_can_post(chat_type=chat_type, member=member):
        return _fail("Bot is admin but cannot post messages")

    title = (chat.get("title") or chat.get("username") or str(chat_id)).strip()
    ok_status = f"{_STATUS_OK_PREFIX} {title}"[:200]

    if persist:
        with transaction.atomic():
            locked = (
                AppConfigSingleton.objects.select_for_update()
                .filter(pk=cfg.pk)
                .first()
            )
            if locked is None:
                return {"ok": False, "reason": "Config missing"}
            current_key = normalize_order_notify_chat(locked.order_notify_chat)
            if current_key and current_key != chat_key:
                return {
                    "ok": False,
                    "reason": "Chat changed during verify — run Verify again",
                }
            locked.order_notify_chat = chat_key
            locked.order_notify_chat_id = chat_id
            locked.order_notify_resolved_for = chat_key
            locked.order_notify_status = ok_status
            locked.save(
                update_fields=[
                    "order_notify_chat",
                    "order_notify_chat_id",
                    "order_notify_resolved_for",
                    "order_notify_status",
                    "updated_at",
                ]
            )

    return {"ok": True, "chat_id": chat_id, "title": title, "status": ok_status}


def _buyer_display_name(user) -> str:
    first = (getattr(user, "telegram_first_name", None) or "").strip()
    last = (getattr(user, "telegram_last_name", None) or "").strip()
    full = f"{first} {last}".strip()
    if full:
        return full
    username = (getattr(user, "telegram_username", None) or "").strip().lstrip("@")
    if username:
        return f"@{username}"
    return "—"


def _format_uzs_amount(amount) -> str:
    try:
        value = Decimal(str(amount)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    except Exception:  # noqa: BLE001
        return str(amount)
    # Space as thousands separator: 11550 → "11 550"
    negative = value < 0
    digits = f"{abs(int(value))}"
    parts: list[str] = []
    while digits:
        parts.append(digits[-3:])
        digits = digits[:-3]
    formatted = " ".join(reversed(parts))
    return f"-{formatted}" if negative else formatted


def payment_method_label_ru(provider: str | None) -> str:
    key = (provider or "").strip().lower()
    if key in {Payment.PROVIDER_INPAY_CLICK, "click"}:
        return "Click"
    if key in {Payment.PROVIDER_INPAY_PAYME, "payme"}:
        return "Payme"
    # card_tg, mock, whop, prime, unknown → card
    return "Карта 💳"


def catalog_product_type(order: BuyOrder) -> str:
    """Return stars|premium|gifts|'' for a BuyOrder (subscriptions are a different model)."""
    meta = order.metadata or {}
    product = str(meta.get("product_type") or "").strip().lower()
    if product in _NOTIFY_PRODUCTS:
        return product
    try:
        if order.asset_id:
            symbol = str(getattr(order.asset, "symbol", "") or "").upper()
            if symbol == "PREMIUM":
                return "premium"
            if symbol == "GIFTS":
                return "gifts"
            if symbol == "NFT":
                return "nft"
            if symbol == "STARS":
                return "stars"
    except Exception:  # noqa: BLE001
        pass
    return product if product in _NOTIFY_PRODUCTS else ""


def is_order_notify_eligible(order: BuyOrder) -> bool:
    """True for completed non-dry catalog buys (purchase logs are always public)."""
    if order.status != BuyOrder.STATUS_COMPLETED or order.dry_run:
        return False
    product = catalog_product_type(order)
    return product in _NOTIFY_PRODUCTS


def _order_quantity(order: BuyOrder) -> int:
    try:
        return int(getattr(order, "quantity", None) or order.amount_crypto or 0)
    except Exception:  # noqa: BLE001
        return 0


def _ru_plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _product_lines(order: BuyOrder) -> tuple[str, str, str]:
    """Return (type_line, amount_label, amount_value) for the TG log.

    Matches premium-service order_logging: Premium uses «Период», gifts use
    «Количество: 1 подарок» with no gift title/details in the log.
    """
    product = catalog_product_type(order) or "stars"
    qty = _order_quantity(order)

    if product == "premium":
        if qty == 12:
            amount = "1 год"
        elif qty == 6:
            amount = "6 месяцев"
        elif qty == 3:
            amount = "3 месяца"
        elif qty > 0:
            amount = f"{qty} {_ru_plural(qty, 'месяц', 'месяца', 'месяцев')}"
        else:
            amount = "—"
        return "Premium 👑", "Период", amount

    if product == "gifts":
        # Always one gift per BuyOrder — never leak gift title / media into the log.
        return "Подарки 🎁", "Количество", "1 подарок"

    if product == "nft":
        return "NFT", "Количество", "1 подарок"

    stars_word = _ru_plural(qty, "звезда", "звезды", "звезд")
    return "Звезды ⭐", "Количество", f"{qty} {stars_word}"


def _fiat_currency_display(currency: str | None) -> str:
    """Human suffix for order totals (admin notify is Russian)."""
    code = (currency or "UZS").upper()
    if code == "UZS":
        return "сум"
    return code


def format_order_completed_message(order: BuyOrder) -> str:
    """Russian plaintext for a completed buy order (Tashkent time)."""
    user = order.user
    buyer = _buyer_display_name(user)
    when = order.completed_at or timezone.now()
    if timezone.is_naive(when):
        when = timezone.make_aware(when, timezone=dt_timezone.utc)
    local = when.astimezone(TASHKENT)
    time_str = local.strftime("%d-%m-%Y %H:%M:%S")

    type_line, amount_label, amount_value = _product_lines(order)

    payment = (
        Payment.objects.filter(order_id=order.id).order_by("-created_at", "-id").first()
    )
    pay_label = payment_method_label_ru(payment.provider if payment else None)

    currency_label = _fiat_currency_display(order.fiat_currency)
    total = _format_uzs_amount(order.amount_fiat)

    number = order.number if order.number is not None else order.id
    return "\n".join(
        [
            f"Заказ №{number} 🆔",
            f"Покупатель: {buyer}",
            f"Время: {time_str}",
            f"Тип: {type_line}",
            f"{amount_label}: {amount_value}",
            f"Способ оплаты: {pay_label}",
            f"Итого: {total} {currency_label} 🏷️",
        ]
    )


def send_order_completed_notify(order_id: str) -> dict[str, Any]:
    """Load order + config and sendMessage. Skips when chat unset / not verified."""
    from .services import get_or_create_app_config

    order = (
        BuyOrder.objects.select_related("user", "asset")
        .filter(id=order_id)
        .first()
    )
    if not order:
        return {"sent": False, "reason": "not_found"}
    if not is_order_notify_eligible(order):
        return {"sent": False, "reason": "not_eligible"}

    from .ops_alerts import deliver_completed_to_ops

    deliver_completed_to_ops(format_order_completed_message(order))

    cfg = get_or_create_app_config()
    chat_key = normalize_order_notify_chat(cfg.order_notify_chat)
    if not chat_key:
        return {"sent": False, "reason": "no_chat"}
    if not order_notify_is_ok(cfg.order_notify_status):
        return {"sent": False, "reason": "not_verified"}
    if not cfg.order_notify_chat_id or normalize_order_notify_chat(cfg.order_notify_resolved_for) != chat_key:
        return {"sent": False, "reason": "binding_stale"}

    token = (cfg.bot_token or "").strip()
    if not token:
        return {"sent": False, "reason": "no_bot_token"}

    text = format_order_completed_message(order)
    chat_id = int(cfg.order_notify_chat_id)
    try:
        _tg_api(
            token,
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text[:4000],
                "disable_web_page_preview": True,
            },
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("order_notify send failed (%s): %s", chat_id, exc)
        desc = str(exc).lower()
        if any(
            x in desc
            for x in (
                "chat not found",
                "blocked",
                "deactivated",
                "forbidden",
                "bot was kicked",
                "not enough rights",
            )
        ):
            with transaction.atomic():
                locked = (
                    AppConfigSingleton.objects.select_for_update()
                    .filter(pk=cfg.pk)
                    .first()
                )
                if locked and locked.order_notify_chat_id == chat_id:
                    locked.order_notify_chat_id = None
                    locked.order_notify_resolved_for = ""
                    locked.order_notify_status = f"Send failed: {str(exc)[:160]}"[:200]
                    locked.save(
                        update_fields=[
                            "order_notify_chat_id",
                            "order_notify_resolved_for",
                            "order_notify_status",
                            "updated_at",
                        ]
                    )
        return {"sent": False, "reason": "send_failed", "error": str(exc)[:200]}

    return {"sent": True, "chat_id": chat_id, "order_id": str(order.id)}


_BALANCE_NOTIFY_CODES = frozenset({"TREASURY_NOT_FUNDED", "INSUFFICIENT_TREASURY"})


def format_order_balance_message(order: BuyOrder) -> str:
    """Russian note when processing stops because the wallet cannot pay."""
    buyer = _buyer_display_name(order.user)
    local = timezone.now().astimezone(TASHKENT)
    type_line, amount_label, amount_value = _product_lines(order)
    currency_label = _fiat_currency_display(order.fiat_currency)
    total = _format_uzs_amount(order.amount_fiat)
    number = order.number if order.number is not None else order.id
    return "\n".join(
        [
            f"Заказ №{number} ⚠️",
            "Не хватает баланса для обработки",
            f"Покупатель: {buyer}",
            f"Время: {local.strftime('%d-%m-%Y %H:%M:%S')}",
            f"Тип: {type_line}",
            f"{amount_label}: {amount_value}",
            f"Итого: {total} {currency_label}",
        ]
    )


def send_order_balance_notify(order_id: str) -> dict[str, Any]:
    """Console recipient only. Other order errors stay silent."""
    order = BuyOrder.objects.select_related("user", "asset").filter(id=order_id).first()
    if not order or order.dry_run:
        return {"sent": False, "reason": "not_found"}
    code = (order.freeze_code or order.failure_code or "").strip()
    if code not in _BALANCE_NOTIFY_CODES:
        return {"sent": False, "reason": "not_balance"}
    from django.core.cache import cache

    key = f"ops:balance_notify:{order.id}"
    try:
        if not cache.add(key, "1", timeout=30 * 60):
            return {"sent": False, "reason": "deduped"}
    except Exception:  # noqa: BLE001
        logger.exception("balance_notify_dedupe_failed order=%s", order_id)
        key = ""
    from .ops_alerts import deliver_completed_to_ops

    result = deliver_completed_to_ops(format_order_balance_message(order))
    if key and not result.get("sent"):
        try:
            cache.delete(key)
        except Exception:  # noqa: BLE001
            logger.exception("balance_notify_dedupe_clear_failed order=%s", order_id)
    return result


def format_premium_manual_paid_message(order: BuyOrder) -> str:
    """Russian plaintext: 1-month Premium is paid and needs a manual grant."""
    user = order.user
    buyer = _buyer_display_name(user)
    when = order.paid_at or timezone.now()
    if timezone.is_naive(when):
        when = timezone.make_aware(when, timezone=dt_timezone.utc)
    local = when.astimezone(TASHKENT)
    time_str = local.strftime("%d-%m-%Y %H:%M:%S")
    type_line, amount_label, amount_value = _product_lines(order)
    payment = Payment.objects.filter(order_id=order.id).order_by("-created_at", "-id").first()
    pay_label = payment_method_label_ru(payment.provider if payment else None)
    currency_label = _fiat_currency_display(order.fiat_currency)
    total = _format_uzs_amount(order.amount_fiat)
    number = order.number if order.number is not None else order.id
    recipient = (order.recipient or order.destination_address or "").lstrip("@")
    return "\n".join(
        [
            f"Заказ №{number} 🆔",
            "Premium на 1 месяц оплачен — нужна ручная выдача.",
            f"Покупатель: {buyer}",
            f"Получатель: @{recipient}" if recipient else "Получатель: —",
            f"Время: {time_str}",
            f"Тип: {type_line}",
            f"{amount_label}: {amount_value}",
            f"Способ оплаты: {pay_label}",
            f"Итого: {total} {currency_label} 🏷️",
        ]
    )


def send_premium_manual_paid_notify(order_id: str) -> dict[str, Any]:
    from django.core.cache import cache

    from .ops_alerts import deliver_completed_to_ops
    from .services import is_manual_premium_order

    order = BuyOrder.objects.select_related("user", "asset").filter(id=order_id).first()
    if not order:
        return {"sent": False, "reason": "not_found"}
    if not is_manual_premium_order(order):
        return {"sent": False, "reason": "not_manual_premium"}
    key = f"ops:premium1_paid:{order.id}"
    try:
        if not cache.add(key, "1", timeout=30 * 60):
            return {"sent": False, "reason": "deduped"}
    except Exception:  # noqa: BLE001
        logger.exception("premium1_paid_notify_dedupe_failed order=%s", order_id)
        key = ""
    result = deliver_completed_to_ops(format_premium_manual_paid_message(order))
    if key and not result.get("sent"):
        try:
            cache.delete(key)
        except Exception:  # noqa: BLE001
            logger.exception("premium1_paid_notify_dedupe_clear_failed order=%s", order_id)
    return result


def enqueue_order_completed_notify(order_id: str) -> None:
    from .tasks import send_order_completed_notify_task

    send_order_completed_notify_task.delay(str(order_id))


def enqueue_premium_manual_paid_notify(order_id: str) -> None:
    from .tasks import send_premium_manual_paid_notify_task

    send_premium_manual_paid_notify_task.delay(str(order_id))
