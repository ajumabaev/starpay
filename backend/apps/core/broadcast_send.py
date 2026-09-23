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


def build_message_reply_markup(message) -> dict[str, Any] | None:
    """Build Telegram InlineKeyboardMarkup from BroadcastMessage.buttons."""
    from .models import BroadcastMessageButton

    buttons = list(
        message.buttons.filter(is_active=True).order_by("position", "id")
    )
    if not buttons:
        return None

    rows: list[list[dict[str, Any]]] = []
    for btn in buttons:
        label = (btn.text or "").strip()[:64]
        url = (btn.url or "").strip()
        if not label or not url:
            continue
        cell: dict[str, Any] = {"text": label}
        if btn.kind == BroadcastMessageButton.KIND_URL:
            cell["url"] = url
        else:
            # Default / web_app — same pattern as bot start_keyboard Open StarPay.
            cell["web_app"] = {"url": url}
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
    """Send one text message. Raises RuntimeError on Telegram API failure."""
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
    """Send one sticker by Telegram file_id. Raises RuntimeError on API failure."""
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
) -> dict[str, Any]:
    """Dispatch text or sticker send based on BroadcastMessage.content_type."""
    from .models import BroadcastMessage

    markup = build_message_reply_markup(message)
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
    text = (message.text or "").strip()
    if not text:
        raise RuntimeError("text message missing body")
    return send_broadcast_text(
        token=token,
        chat_id=chat_id,
        text=text,
        parse_mode=message.parse_mode or "",
        reply_markup=markup,
    )
