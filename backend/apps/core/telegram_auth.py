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
