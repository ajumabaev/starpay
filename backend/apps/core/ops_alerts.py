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


def _console_notify_ready() -> None:
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS console_order_notify (
                id smallint PRIMARY KEY,
                username varchar(64) NOT NULL DEFAULT '',
                telegram_id bigint NULL,
                resolved_for varchar(64) NOT NULL DEFAULT ''
            )
            """
        )
        cursor.execute(
            "INSERT INTO console_order_notify (id) VALUES (1) ON CONFLICT (id) DO NOTHING"
        )


def console_notify_get() -> dict[str, Any]:
    _console_notify_ready()
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT username, telegram_id, resolved_for FROM console_order_notify WHERE id = 1"
        )
        row = cursor.fetchone()
    if row and (row[0] or "").strip():
        return {"username": row[0] or "", "telegram_id": row[1], "resolved_for": row[2] or ""}
    cfg = get_or_create_app_config()
    username = normalize_ops_alert_username(getattr(cfg, "ops_alert_telegram_username", ""))
    resolved = normalize_ops_alert_username(getattr(cfg, "ops_alert_resolved_for", ""))
    telegram_id = getattr(cfg, "ops_alert_telegram_id", None)
    if username and telegram_id and resolved == username:
        console_notify_set(username=username, telegram_id=int(telegram_id), resolved_for=username)
        return {"username": username, "telegram_id": int(telegram_id), "resolved_for": username}
    return {"username": "", "telegram_id": None, "resolved_for": ""}


def console_notify_set(*, username: str, telegram_id: int | None, resolved_for: str) -> None:
    """Completed-order recipient for the console. Does not touch StarPay/Bitz ops alerts."""
    _console_notify_ready()
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE console_order_notify
            SET username = %s, telegram_id = %s, resolved_for = %s
            WHERE id = 1
            """,
            (username[:64], telegram_id, resolved_for[:64]),
        )


def deliver_completed_to_ops(text: str) -> dict[str, Any]:
    """DM the console recipient from this project's bot."""
    message = (text or "").strip()
    if not message:
        return {"sent": False, "reason": "empty"}
    cfg = get_or_create_app_config()
    stored = console_notify_get()
    username = normalize_ops_alert_username(stored["username"])
    if not username or not stored["telegram_id"]:
        return {"sent": False, "reason": "no_recipient"}
    if normalize_ops_alert_username(stored["resolved_for"]) != username:
        return {"sent": False, "reason": "unresolved"}
    token = (getattr(cfg, "bot_token", "") or "").strip()
    if not token:
        return {"sent": False, "reason": "no_bot_token"}
    chat_id = int(stored["telegram_id"])
    try:
        _tg_api(
            token,
            "sendMessage",
            {"chat_id": chat_id, "text": message[:4000], "disable_web_page_preview": True},
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Completed-order notify failed (@%s): %s", username, exc)
        return {"sent": False, "reason": "send_failed"}
    return {"sent": True, "username": username, "chat_id": chat_id}


def send_ops_alert(text: str) -> dict[str, Any]:
    """Failure and risk alerts are not sent to the console recipient."""
    return {"sent": False, "reason": "completed_only"}


def _send_ops_alert_unused(text: str) -> dict[str, Any]:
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
    code = (getattr(order, "failure_code", None) or getattr(order, "freeze_code", None) or "").strip()
    reason = (getattr(order, "failure_reason", None) or getattr(order, "freeze_reason", None) or "").strip()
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


def enqueue_order_frozen_alert(order) -> None:
    username = ""
    try:
        username = getattr(order.user, "telegram_username", "") or ""
    except Exception:  # noqa: BLE001
        username = ""
    user_bit = f"@{username}" if username else f"user#{order.user_id}"
    code = (getattr(order, "freeze_code", None) or getattr(order, "failure_code", None) or "").strip()
    reason = (getattr(order, "freeze_reason", None) or getattr(order, "failure_reason", None) or "").strip()
    source = (getattr(order, "freeze_source", None) or "").strip()
    lines = [
        "🧊 Order frozen — manual review required",
        f"Order №{order.number or order.id}",
        f"Code: {code or '—'}",
        f"Reason: {reason or '—'}",
        f"Source: {source or '—'}",
        f"User: {user_bit}",
        f"Fiat: {order.amount_fiat} {order.fiat_currency}",
        f"Crypto: {order.amount_crypto}",
    ]
    if (source or "").strip() in {"risk_engine", "admin"}:
        lines.append("Account risk hold may be armed. User still sees Processing.")
    else:
        lines.append("Transaction freeze only — other money ops still allowed.")
    lines.append("Unfreeze + Process in admin when ready.")
    enqueue_ops_alert("\n".join(lines))


_RISK_REVIEW_ALERT_TTL_SEC = 90


def enqueue_risk_review_alert(
    *,
    user,
    event: str,
    code: str = "",
    reason: str = "",
    headline: str = "",
    extra_lines: list[str] | None = None,
    ttl_sec: int = _RISK_REVIEW_ALERT_TTL_SEC,
) -> bool:
    """Throttled ops ping for serious risk decisions (hold / block / subject stuck).

    Dedupes by ``user_id:event`` so account-hold + freeze paths do not spam.
    Safe from workers — never raises to callers.
    """
    if user is None:
        return False
    user_id = getattr(user, "id", None)
    if not user_id:
        return False
    event_key = (event or "").strip().lower()[:80]
    if not event_key:
        return False
    key = f"{int(user_id)}:{event_key}"
    ttl = max(30, int(ttl_sec))
    try:
        from django.core.cache import cache

        if not cache.add(f"ops:risk_review:{key}", "1", timeout=ttl):
            return False
    except Exception:  # noqa: BLE001
        logger.exception("risk_review_alert_throttle_failed key=%s", key)
        # Fall through — better a duplicate than a silent miss.

    username = ""
    try:
        username = getattr(user, "telegram_username", "") or ""
    except Exception:  # noqa: BLE001
        username = ""
    user_bit = f"@{username}" if username else f"user#{user_id}"
    title = (headline or "").strip() or "🛡️ Risk review — manual attention"
    lines = [
        title,
        f"User: {user_bit}",
        f"Code: {(code or '—').strip() or '—'}",
        f"Reason: {(reason or '—').strip() or '—'}",
        f"Event: {(event or '—').strip() or '—'}",
    ]
    for line in extra_lines or ():
        text = str(line or "").strip()
        if text:
            lines.append(text)
    try:
        enqueue_ops_alert("\n".join(lines)[:4000])
    except Exception:  # noqa: BLE001
        logger.exception("risk_review_alert_enqueue_failed user=%s event=%s", user_id, event)
        return False
    return True


# Client-facing failures that lose checkouts / trust — alert ops (throttled).
# Intentionally excludes auth probes, validation, 404 scanners, and rate limits.
_CLIENT_OPS_ALERT_CODES: frozenset[str] = frozenset(
    {
        "FRAGMENT_BLOCKED",
        "FRAGMENT_ERROR",
        "FRAGMENT_CONFIG",
        "FRAGMENT_AUTH_REQUIRED",
        "FRAGMENT_AUTH_FAILED",
        "FRAGMENT_AUTH_TIMEOUT",
        "FRAGMENT_AUTH_IN_PROGRESS",
        "FRAGMENT_FULFILL_FAILED",
        "QUOTE_UNAVAILABLE",
        "INTERNAL_ERROR",
        "REQUEST_FAILED",
        "PAYMENT_UNAVAILABLE",
        "PAYMENT_CARD_UNAVAILABLE",
        "PAYMENT_CAPACITY",
        "PAYMENT_NOT_PAYABLE",
        "PAYMENT_AMOUNT_MISMATCH",
        "PAYMENT_CURRENCY_MISMATCH",
        "PAYMENT_PROVIDER_MISMATCH",
        "PAYMENT_CALLBACK_BLOCKED",
        "ORDER_NOT_PAYABLE",
        "MAINTENANCE_MODE",
        "LIVE_EXECUTION_REQUIRED",
        "TREASURY_NOT_FUNDED",
        "INSUFFICIENT_TREASURY",
        "TREASURY_NOT_CONFIGURED",
        "SWAP_EXECUTOR_UNAVAILABLE",
        "GIFT_ACCOUNT_NOT_READY",
        "GIFT_ACCOUNT_UNAUTHORIZED",
        "GIFT_SEND_FAILED",
        "GIFT_STARS_TOPUP_TIMEOUT",
        "NFT_CUSTODY_NOT_READY",
        "NFT_CUSTODY_NOT_CONFIGURED",
        "NFT_SEND_FAILED",
        "NFT_FLOOD_WAIT",
        "REWARD_WITHDRAW_FAILED",
        "REWARD_WITHDRAW_DISABLED",
        "BINANCE_UNDERFUNDED",
        "BINANCE_NOT_CONFIGURED",
        "BINANCE_API",
        "BINANCE_HTTP",
        "BINANCE_CONVERT",
        "COST_EXCEEDED",
        "FULFILLMENT_FAILED",
        "CONFIRM_TIMEOUT",
    }
)

_CLIENT_OPS_ALERT_TTL_SEC = 15 * 60


def maybe_enqueue_client_ops_alert(
    *,
    code: str,
    message: str = "",
    path: str = "",
    status_code: int = 0,
) -> bool:
    """Notify ops when a user hits a high-impact API error. Deduped per code (15m).

    Returns True if an alert was enqueued. Safe to call from request handlers.
    """
    key = (code or "").strip().upper()
    if not key:
        return False
    # Transient gift-media stampede / busy — noisy for ops, recoverable by clients.
    if key == "GIFT_MEDIA_UNAVAILABLE":
        return False
    status = int(status_code or 0)
    # Unknown 5xx also matter; 4xx noise (auth/validation) does not.
    if key not in _CLIENT_OPS_ALERT_CODES and status < 500:
        return False
    try:
        from django.core.cache import cache

        if not cache.add(f"ops:client_alert:{key}", "1", timeout=_CLIENT_OPS_ALERT_TTL_SEC):
            return False
    except Exception:  # noqa: BLE001
        logger.exception("ops_client_alert_throttle_failed code=%s", key)
        return False

    lines = [
        f"⚠️ Client error: {key}",
    ]
    if path:
        lines.append(f"Path: {path}")
    if status:
        lines.append(f"HTTP: {status}")
    detail = (message or "").strip()
    if detail:
        lines.append(f"Detail: {detail[:400]}")
    lines.append(
        "Users may see a toast / fail checkout. Check Fragment proxy, treasury, "
        "maintenance, or payment providers."
    )
    try:
        enqueue_ops_alert("\n".join(lines))
    except Exception:  # noqa: BLE001
        logger.exception("ops_client_alert_enqueue_failed code=%s", key)
        return False
    return True


_OPS_LOSS_ALERT_TTL_SEC = 15 * 60


def enqueue_ops_loss_alert(
    *,
    kind: str,
    text: str,
    ttl_sec: int = _OPS_LOSS_ALERT_TTL_SEC,
) -> bool:
    """Throttled ops ping for money/conversion loss that may never raise ClientError.

    ``kind`` is the dedupe key (e.g. ``payment_unmatched:9950:1234`` or ``fulfill_partial:<uuid>``).
    Safe from workers / monitors — never raises to callers.
    """
    key = (kind or "").strip().lower()[:180]
    message = (text or "").strip()
    if not key or not message:
        return False
    ttl = max(60, int(ttl_sec))
    try:
        from django.core.cache import cache

        if not cache.add(f"ops:loss_alert:{key}", "1", timeout=ttl):
            return False
    except Exception:  # noqa: BLE001
        logger.exception("ops_loss_alert_throttle_failed kind=%s", key)
        return False
    try:
        enqueue_ops_alert(message[:4000])
    except Exception:  # noqa: BLE001
        logger.exception("ops_loss_alert_enqueue_failed kind=%s", key)
        return False
    return True
