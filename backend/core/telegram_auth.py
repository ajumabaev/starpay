"""
Shared Telegram WebApp initData validation utility.

Single source of truth for HMAC verification + auth_date freshness check.
Used by both TelegramAuthMiddleware and the tg-login API endpoint.
"""
import hashlib
import hmac
import json
import logging
import time
from urllib.parse import parse_qsl

from django.conf import settings

logger = logging.getLogger(__name__)

# Reject initData older than this (Telegram recommends 5-10 minutes)
INIT_DATA_MAX_AGE_SECONDS = 10 * 60


def validate_telegram_init_data(init_data: str) -> dict | None:
    """
    Validates Telegram WebApp initData per official spec.

    Steps:
      1. Parse the query-string formatted payload.
      2. Verify the HMAC-SHA256 signature using BOT_TOKEN.
      3. Reject tokens with an auth_date older than INIT_DATA_MAX_AGE_SECONDS.

    Returns the parsed params dict (without 'hash') on success, None on any failure.

    Reference: https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
    """
    try:
        params = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = params.pop('hash', None)
        if not received_hash:
            logger.warning("validate_telegram_init_data: 'hash' field missing")
            return None

        # ── 1. HMAC verification ──────────────────────────────────────────────
        data_check_string = '\n'.join(
            f"{k}={v}" for k, v in sorted(params.items())
        )
        secret_key = hmac.new(
            b"WebAppData",
            settings.BOT_TOKEN.encode('utf-8'),
            hashlib.sha256,
        ).digest()
        expected_hash = hmac.new(
            secret_key,
            data_check_string.encode('utf-8'),
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(expected_hash, received_hash):
            logger.warning("validate_telegram_init_data: HMAC mismatch — possible replay/forgery")
            return None

        # ── 2. auth_date freshness check ──────────────────────────────────────
        auth_date_str = params.get('auth_date')
        if not auth_date_str:
            logger.warning("validate_telegram_init_data: 'auth_date' field missing")
            return None

        try:
            auth_date = int(auth_date_str)
        except (ValueError, TypeError):
            logger.warning("validate_telegram_init_data: 'auth_date' is not a valid integer")
            return None

        age_seconds = int(time.time()) - auth_date
        if age_seconds > INIT_DATA_MAX_AGE_SECONDS:
            logger.warning(
                "validate_telegram_init_data: initData expired (age=%ds, max=%ds)",
                age_seconds,
                INIT_DATA_MAX_AGE_SECONDS,
            )
            return None

        return params

    except Exception:
        logger.exception("validate_telegram_init_data failed")
        return None


def parse_tg_user(params: dict) -> dict:
    """
    Extract user fields from already-validated initData params.
    Returns a dict with 'id', 'first_name', 'last_name', 'username', 'language_code'.
    """
    try:
        return json.loads(params.get('user', '{}'))
    except (json.JSONDecodeError, TypeError):
        return {}
