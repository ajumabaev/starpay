"""Thin Telegram Bot API helper for broadcast sends."""

from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

TG_API = "https://api.telegram.org"

_BLOCK_MARKERS = (
    "blocked",
    "forbidden",
    "chat not found",
    "deactivated",
    "bot was kicked",
    "user is deactivated",
)


def tg_api(token: str, method: str, payload: dict[str, Any]) -> dict[str, Any]:
    with httpx.Client(timeout=15.0) as client:
        response = client.post(f"{TG_API}/bot{token}/{method}", json=payload)
        data = response.json()
    if not data.get("ok"):
        raise RuntimeError(str(data.get("description") or f"Telegram {method} failed"))
    result = data.get("result")
    return result if isinstance(result, dict) else {"value": result}


def is_bot_block_error(exc: BaseException | str) -> bool:
    desc = str(exc).lower()
    return any(marker in desc for marker in _BLOCK_MARKERS)


def send_broadcast_text(
    *,
    token: str,
    chat_id: int,
    text: str,
    parse_mode: str = "HTML",
) -> dict[str, Any]:
    """Send one text message. Raises RuntimeError on Telegram API failure."""
    body: dict[str, Any] = {
        "chat_id": int(chat_id),
        "text": (text or "")[:4096],
        "disable_web_page_preview": True,
    }
    mode = (parse_mode or "").strip()
    if mode:
        body["parse_mode"] = mode
    return tg_api(token, "sendMessage", body)
