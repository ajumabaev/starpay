"""Local browser sign-in without Telegram (development only)."""

from __future__ import annotations

DEV_BROWSER_TELEGRAM_ID = 900_000_001


def dev_browser_auth_enabled() -> bool:
    from config.env import debug_enabled, env

    return debug_enabled() and env("DEV_BROWSER_AUTH_ENABLED", "0") == "1"


def dev_browser_tg_user() -> dict[str, str | int]:
    return {
        "id": DEV_BROWSER_TELEGRAM_ID,
        "first_name": "Dev",
        "last_name": "Local",
        "username": "dev_local",
        "photo_url": "",
        "language_code": "ru",
    }