"""Telegram Mini App initData validation (official WebAppData HMAC)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any
from urllib.parse import parse_qsl

from django.conf import settings

from .exceptions import ClientError
from .services import get_or_create_app_config


def verify_telegram_webapp_init_data(init_data: str) -> dict[str, Any]:
    """Validate Mini App initData and return parsed Telegram user dict."""
    cfg = get_or_create_app_config()
    bot_token = cfg.bot_token
    if not bot_token:
        raise ClientError("BOT_NOT_CONFIGURED", "Telegram bot is not configured", 500)
    if not init_data or not init_data.strip():
        raise ClientError("TG_INIT_DATA_MISSING", "Telegram init data is required", 401)

    parsed = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = parsed.pop("hash", "")
    if not received_hash:
        raise ClientError("TG_AUTH_FAILED", "Telegram verification failed", 401)

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    expected_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_hash, received_hash):
        raise ClientError("TG_AUTH_FAILED", "Telegram verification failed", 401)

    auth_date = int(parsed.get("auth_date") or "0")
    ttl = int(getattr(settings, "TELEGRAM_INIT_DATA_TTL_SECONDS", 300))
    if not auth_date or abs(int(time.time()) - auth_date) > ttl:
        raise ClientError("TG_AUTH_EXPIRED", "Telegram auth expired", 401)

    try:
        user_data = json.loads(parsed.get("user") or "{}")
    except json.JSONDecodeError as exc:
        raise ClientError("TG_AUTH_FAILED", "Telegram verification failed", 401) from exc
    if not user_data.get("id"):
        raise ClientError("TG_AUTH_FAILED", "Telegram id is missing", 401)
    return user_data


def verify_telegram_login_widget(init_data: str) -> dict[str, Any]:
    """Validate Telegram Login Widget callback (website sign-in, not WebAppData)."""
    cfg = get_or_create_app_config()
    bot_token = cfg.bot_token
    if not bot_token:
        raise ClientError("BOT_NOT_CONFIGURED", "Telegram bot is not configured", 500)
    if not init_data or not init_data.strip():
        raise ClientError("TG_INIT_DATA_MISSING", "Telegram init data is required", 401)

    parsed = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = parsed.pop("hash", "")
    if not received_hash:
        raise ClientError("TG_AUTH_FAILED", "Telegram verification failed", 401)

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    secret_key = hashlib.sha256(bot_token.encode("utf-8")).digest()
    expected_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_hash, received_hash):
        raise ClientError("TG_AUTH_FAILED", "Telegram verification failed", 401)

    auth_date = int(parsed.get("auth_date") or "0")
    ttl = int(getattr(settings, "TELEGRAM_INIT_DATA_TTL_SECONDS", 86400))
    if not auth_date or abs(int(time.time()) - auth_date) > ttl:
        raise ClientError("TG_AUTH_EXPIRED", "Telegram auth expired", 401)

    try:
        telegram_id = int(parsed.get("id") or "0")
    except (TypeError, ValueError) as exc:
        raise ClientError("TG_AUTH_FAILED", "Telegram id is missing", 401) from exc
    if telegram_id <= 0:
        raise ClientError("TG_AUTH_FAILED", "Telegram id is missing", 401)

    return {
        "id": telegram_id,
        "first_name": parsed.get("first_name") or "",
        "last_name": parsed.get("last_name") or "",
        "username": parsed.get("username") or "",
        "photo_url": parsed.get("photo_url") or "",
        "language_code": "",
    }
