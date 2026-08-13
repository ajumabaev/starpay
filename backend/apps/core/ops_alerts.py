"""Ops alerts to a single Telegram username configured in admin Settings.

Always reloads AppConfig from DB before send. Cached chat_id is used only when
`ops_alert_resolved_for` matches the current username — changing the username
clears the binding so previous recipients never receive new alerts.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from django.db import transaction

from .models import AppConfigSingleton
from .services import get_or_create_app_config

logger = logging.getLogger(__name__)

TG_API = "https://api.telegram.org"


def normalize_ops_alert_username(value: str | None) -> str:
    return (value or "").strip().lstrip("@").lower()[:64]


def clear_ops_alert_binding(cfg: AppConfigSingleton) -> None:
    cfg.ops_alert_telegram_id = None
    cfg.ops_alert_resolved_for = ""


def bind_ops_alert_recipient(*, telegram_id: int, telegram_username: str | None) -> bool:
    """If this TG user matches the configured ops alert username, cache their chat id."""
    username = normalize_ops_alert_username(telegram_username)
    if not username or not telegram_id:
        return False
    with transaction.atomic():
        cfg = (
            AppConfigSingleton.objects.select_for_update()
            .filter(singleton_key="default")
            .first()
        )
        if cfg is None:
            return False
        target = normalize_ops_alert_username(cfg.ops_alert_telegram_username)
        if not target or target != username:
            return False
        if (
            cfg.ops_alert_telegram_id == int(telegram_id)
            and normalize_ops_alert_username(cfg.ops_alert_resolved_for) == username
        ):
            return False
        cfg.ops_alert_telegram_id = int(telegram_id)
        cfg.ops_alert_resolved_for = username
        cfg.save(update_fields=["ops_alert_telegram_id", "ops_alert_resolved_for", "updated_at"])
        logger.info("Ops alert recipient bound: @%s -> %s", username, telegram_id)
        return True


def _tg_api(token: str, method: str, payload: dict[str, Any]) -> dict[str, Any]:
    with httpx.Client(timeout=15.0) as client:
        response = client.post(f"{TG_API}/bot{token}/{method}", json=payload)
        data = response.json()
    if not data.get("ok"):
        raise RuntimeError(str(data.get("description") or f"Telegram {method} failed"))
    result = data.get("result")
    return result if isinstance(result, dict) else {"value": result}


def _invalidate_binding_if_stale(cfg_pk: int, *, chat_id: int, username: str) -> None:
    with transaction.atomic():
        locked = AppConfigSingleton.objects.select_for_update().filter(pk=cfg_pk).first()
        if locked is None:
            return
        if locked.ops_alert_telegram_id != chat_id:
            return
        if normalize_ops_alert_username(locked.ops_alert_telegram_username) != username:
            return
        clear_ops_alert_binding(locked)
        locked.save(update_fields=["ops_alert_telegram_id", "ops_alert_resolved_for", "updated_at"])


def resolve_ops_alert_chat_id(cfg: AppConfigSingleton) -> int | None:
    username = normalize_ops_alert_username(cfg.ops_alert_telegram_username)
    if not username:
        return None
    token = cfg.bot_token
    if not token:
        return None

    if cfg.ops_alert_telegram_id and normalize_ops_alert_username(cfg.ops_alert_resolved_for) == username:
        return int(cfg.ops_alert_telegram_id)

    try:
        chat = _tg_api(token, "getChat", {"chat_id": f"@{username}"})
        chat_id = int(chat["id"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("Ops alert: cannot resolve @%s: %s", username, exc)
        return None

    with transaction.atomic():
        locked = AppConfigSingleton.objects.select_for_update().filter(pk=cfg.pk).first()
        if locked is None:
            return None
        # Admin may have changed recipient while getChat was in flight.
        if normalize_ops_alert_username(locked.ops_alert_telegram_username) != username:
            return None
        locked.ops_alert_telegram_id = chat_id
        locked.ops_alert_resolved_for = username
        locked.save(update_fields=["ops_alert_telegram_id", "ops_alert_resolved_for", "updated_at"])
    return chat_id


def send_ops_alert(text: str) -> dict[str, Any]:
    """Deliver text to the *current* ops alert username only (never a previous one)."""
    message = (text or "").strip()
    if not message:
        return {"sent": False, "reason": "empty"}

    cfg = get_or_create_app_config()
    username = normalize_ops_alert_username(cfg.ops_alert_telegram_username)
    if not username:
        return {"sent": False, "reason": "no_recipient"}

    token = cfg.bot_token
    if not token:
        return {"sent": False, "reason": "no_bot_token"}

    chat_id = resolve_ops_alert_chat_id(cfg)
    if chat_id is None:
        return {"sent": False, "reason": "unresolved_recipient"}

    # Re-read after resolve so a mid-flight admin change cannot notify the old user.
    cfg = get_or_create_app_config()
    current_username = normalize_ops_alert_username(cfg.ops_alert_telegram_username)
    if current_username != username:
        return {"sent": False, "reason": "recipient_changed"}
    if normalize_ops_alert_username(cfg.ops_alert_resolved_for) == current_username and cfg.ops_alert_telegram_id:
        chat_id = int(cfg.ops_alert_telegram_id)
    elif cfg.ops_alert_telegram_id != chat_id:
        return {"sent": False, "reason": "recipient_changed"}

    try:
        _tg_api(
            token,
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": message[:4000],
                "disable_web_page_preview": True,
            },
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Ops alert send failed (@%s / %s): %s", username, chat_id, exc)
        desc = str(exc).lower()
        if any(x in desc for x in ("chat not found", "blocked", "deactivated", "forbidden", "bot was kicked")):
            _invalidate_binding_if_stale(cfg.pk, chat_id=chat_id, username=username)
        return {"sent": False, "reason": "send_failed", "error": str(exc)[:200]}

    return {"sent": True, "username": username, "chat_id": chat_id}


def enqueue_ops_alert(text: str) -> None:
    from .tasks import send_ops_alert_task

    send_ops_alert_task.delay(text)


_FAILURE_HEADLINES: dict[str, str] = {
    "TREASURY_NOT_FUNDED": "❌ Insufficient USDT/TON on Fragment wallet",
    "INSUFFICIENT_TREASURY": "❌ Insufficient treasury USDT balance (internal ledger)",
    "FRAGMENT_NOT_CONFIGURED": "❌ Fragment wallet is not configured",
    "FRAGMENT_AUTH_REQUIRED": "❌ Fragment session expired — re-authenticate in admin",
    "FRAGMENT_AUTH_TIMEOUT": "⏳ Fragment Telegram login was not confirmed in time",
    "FRAGMENT_AUTH_IN_PROGRESS": "⏳ Fragment login already waiting for Telegram confirm",
    "FRAGMENT_BLOCKED": "⚠️ Fragment temporarily blocked (Cloudflare/WAF)",
    "FRAGMENT_FULFILL_FAILED": "❌ Fragment Stars purchase failed",
    "FRAGMENT_ERROR": "❌ Fragment API error",
    "INVALID_RECIPIENT": "❌ Invalid Telegram recipient",
    "CONFIRM_TIMEOUT": "⏳ Provider confirmation timed out (safe to retry)",
    "COST_EXCEEDED": "📉 Market moved — fill would lose money",
    "FULFILLMENT_FAILED": "❌ Fulfillment failed",
    "LIVE_EXECUTION_REQUIRED": "⛔ Live execution disabled / Fragment wallet missing",
    "BINANCE_API": "❌ Binance API error",
    "BINANCE_HTTP": "❌ Binance request failed",
    "BINANCE_NOT_CONFIGURED": "❌ Binance API keys missing in .env",
    "BINANCE_CONVERT": "❌ Binance convert to USDT failed",
    "BINANCE_UNDERFUNDED": "❌ Binance has no USDT/TON/UZS to top up Fragment",
}


def _failure_headline(code: str, reason: str) -> str:
    key = (code or "").strip().upper()
    if key in _FAILURE_HEADLINES:
        return _FAILURE_HEADLINES[key]
    if reason:
        return f"❌ {reason}"
    return "❌ Order failed"


def enqueue_order_failed_alert(order) -> None:
    username = ""
    try:
        username = getattr(order.user, "telegram_username", "") or ""
    except Exception:  # noqa: BLE001
        username = ""
    asset_symbol = ""
    try:
        asset_symbol = getattr(getattr(order, "asset", None), "symbol", "") or ""
    except Exception:  # noqa: BLE001
        asset_symbol = ""
    user_bit = f"@{username}" if username else f"user#{order.user_id}"
    code = (getattr(order, "failure_code", None) or "").strip()
    reason = (getattr(order, "failure_reason", None) or "").strip()
    headline = _failure_headline(code, reason)

    lines = [
        headline,
        f"Order №{order.number or order.id}",
        f"Code: {code or '—'}",
        f"Reason: {reason or '—'}",
        f"User: {user_bit}",
        f"Fiat: {order.amount_fiat} {order.fiat_currency}",
        f"Crypto: {order.amount_crypto} {asset_symbol or '—'}",
    ]

    if code == "TREASURY_NOT_FUNDED":
        lines.append(
            "Fragment cannot pay this order (USDT/TON too low). Binance auto top-up was "
            "queued. If Binance also has no USDT/TON/UZS you will get a separate alert — "
            "fund Spot or Funding, then retry the order after the TON wallet credits."
        )

    enqueue_ops_alert("\n".join(lines))
