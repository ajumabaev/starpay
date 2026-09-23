"""Thin Telegram Bot API helper for broadcast sends."""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import httpx

from .broadcast_i18n import resolve_button_cell, resolve_message_text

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

_RETRY_AFTER_RE = re.compile(r"retry after (\d+)", re.IGNORECASE)


class TelegramFloodError(RuntimeError):
    """Telegram flood / 429 — wait ``retry_after`` seconds then retry."""

    def __init__(self, retry_after: int, description: str = ""):
        self.retry_after = max(int(retry_after), 1)
        super().__init__(description or f"Telegram flood: retry after {self.retry_after}")


def tg_api(token: str, method: str, payload: dict[str, Any]) -> dict[str, Any]:
    with httpx.Client(timeout=15.0) as client:
        response = client.post(f"{TG_API}/bot{token}/{method}", json=payload)
        data = response.json()
    if not data.get("ok"):
        desc = str(data.get("description") or f"Telegram {method} failed")
        params = data.get("parameters") if isinstance(data.get("parameters"), dict) else {}
        retry_after = params.get("retry_after")
        if retry_after is None:
            match = _RETRY_AFTER_RE.search(desc)
            if match:
                retry_after = int(match.group(1))
        if retry_after is not None or response.status_code == 429:
            raise TelegramFloodError(int(retry_after or 5), desc)
        raise RuntimeError(desc)
    result = data.get("result")
    return result if isinstance(result, dict) else {"value": result}


def is_bot_block_error(exc: BaseException | str) -> bool:
    desc = str(exc).lower()
    return any(marker in desc for marker in _BLOCK_MARKERS)


def is_flood_error(exc: BaseException | str) -> bool:
    if isinstance(exc, TelegramFloodError):
        return True
    desc = str(exc).lower()
    return "too many requests" in desc or "retry after" in desc or "flood" in desc


def build_message_reply_markup(message, locale: str | None) -> dict[str, Any] | None:
    """Build Telegram InlineKeyboardMarkup from preset buttons for a locale."""
    buttons = list(
        message.buttons.filter(is_active=True).order_by("position", "id")
    )
    if not buttons:
        return None

    rows: list[list[dict[str, Any]]] = []
    for btn in buttons:
        cell = resolve_button_cell(btn, locale)
        if cell:
            rows.append([cell])
    if not rows:
        return None
    return {"inline_keyboard": rows}


def send_broadcast_text(
    *,
    token: str,
    chat_id: int,
    text: str,
    parse_mode: str = "HTML",
    reply_markup: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "chat_id": int(chat_id),
        "text": (text or "")[:4096],
        "disable_web_page_preview": True,
    }
    mode = (parse_mode or "").strip()
    if mode:
        body["parse_mode"] = mode
    if reply_markup:
        body["reply_markup"] = reply_markup
    return tg_api(token, "sendMessage", body)


def send_broadcast_sticker(
    *,
    token: str,
    chat_id: int,
    sticker_file_id: str,
    reply_markup: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "chat_id": int(chat_id),
        "sticker": (sticker_file_id or "").strip(),
    }
    if reply_markup:
        body["reply_markup"] = reply_markup
    return tg_api(token, "sendSticker", body)


def send_broadcast_message(
    *,
    token: str,
    chat_id: int,
    message,
    locale: str | None = None,
) -> dict[str, Any]:
    """Dispatch text or sticker. Single attempt — no automatic retries (admin can re-send)."""
    from .models import BroadcastMessage

    markup = build_message_reply_markup(message, locale)
    if message.content_type == BroadcastMessage.CONTENT_STICKER:
        file_id = (message.sticker_file_id or "").strip()
        if not file_id:
            raise RuntimeError("sticker message missing sticker_file_id")
        return send_broadcast_sticker(
            token=token,
            chat_id=chat_id,
            sticker_file_id=file_id,
            reply_markup=markup,
        )
    text = resolve_message_text(message, locale)
    if not text:
        raise RuntimeError("text message missing localized body")
    return send_broadcast_text(
        token=token,
        chat_id=chat_id,
        text=text,
        parse_mode=message.parse_mode or "",
        reply_markup=markup,
    )
