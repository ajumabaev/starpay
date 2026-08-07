"""Parse community channel URLs and check Telegram membership via getChatMember."""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urlparse

import httpx
from django.core.cache import cache

logger = logging.getLogger(__name__)

TG_API = "https://api.telegram.org"
_CHANNEL_USER_RE = re.compile(r"^[A-Za-z0-9_]{4,64}$")
MEMBER_STATUSES = frozenset({"creator", "administrator", "member", "restricted"})

# Chat title + photo file_path — avoid hammering Telegram on every sheet open.
CHANNEL_META_CACHE_TTL = 6 * 60 * 60
CHANNEL_META_CACHE_PREFIX = "core:channel_meta:"


def is_telegram_chat_member(status: str | None) -> bool:
    return str(status or "").strip() in MEMBER_STATUSES


def resolve_telegram_chat_id(raw: str | None) -> str | None:
    """Normalize @user, username, or -100… id for Bot API chat_id."""
    value = (raw or "").strip()
    if not value:
        return None
    if value.startswith("-"):
        return value
    if value.startswith("@"):
        name = value[1:]
        return f"@{name}" if _CHANNEL_USER_RE.match(name) else None
    if _CHANNEL_USER_RE.match(value):
        return f"@{value}"
    parsed = parse_community_channel(value)
    return parsed



def parse_community_channel(url: str | None) -> str | None:
    """Return @channel username or -100… id from a t.me / telegram.me link."""
    raw = (url or "").strip()
    if not raw:
        return None
    if raw.startswith("@"):
        name = raw[1:].strip()
        return f"@{name}" if _CHANNEL_USER_RE.match(name) else None

    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    host = (parsed.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host not in {"t.me", "telegram.me", "telegram.dog"}:
        return None

    parts = [p for p in (parsed.path or "").split("/") if p]
    if not parts:
        return None
    first = parts[0]
    if first.startswith("+"):
        return None
    if first.lower() in {"joinchat", "s", "c", "addstickers", "share"}:
        if first.lower() == "c" and len(parts) >= 2 and parts[1].isdigit():
            return f"-100{parts[1]}"
        return None
    if _CHANNEL_USER_RE.match(first):
        return f"@{first}"
    return None


def normalize_telegram_channel_url(url: str | None) -> str | None:
    chat = parse_community_channel(url)
    if not chat:
        return None
    if chat.startswith("@"):
        return f"https://t.me/{chat[1:]}"
    raw = (url or "").strip()
    return raw if raw else None


def _tg_post(token: str, method: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    try:
        with httpx.Client(timeout=8.0) as client:
            response = client.post(f"{TG_API}/bot{token}/{method}", json=payload)
            data = response.json()
    except httpx.HTTPError as exc:
        logger.info("telegram_%s network error: %s", method, exc)
        return None
    if not data.get("ok"):
        logger.info("telegram_%s failed: %s", method, data.get("description"))
        return None
    result = data.get("result")
    return result if isinstance(result, dict) else None


def _tg_get_chat_member(token: str, chat_id: str, user_id: int) -> dict[str, Any] | None:
    return _tg_post(token, "getChatMember", {"chat_id": chat_id, "user_id": int(user_id)})


def _tg_get_chat(token: str, chat_id: str) -> dict[str, Any] | None:
    return _tg_post(token, "getChat", {"chat_id": chat_id})


def _tg_get_file_path(token: str, file_id: str) -> str | None:
    result = _tg_post(token, "getFile", {"file_id": file_id})
    if not result:
        return None
    path = (result.get("file_path") or "").strip()
    return path or None


def _meta_cache_key(chat: str) -> str:
    return f"{CHANNEL_META_CACHE_PREFIX}{chat}"


def fetch_channel_meta(*, token: str, chat: str) -> dict[str, str]:
    """Return {title, file_path} for the community channel (cached)."""
    key = _meta_cache_key(chat)
    cached = cache.get(key)
    if isinstance(cached, dict):
        return {
            "title": str(cached.get("title") or ""),
            "file_path": str(cached.get("file_path") or ""),
        }

    title = ""
    file_path = ""
    chat_info = _tg_get_chat(token, chat)
    if chat_info:
        title = str(chat_info.get("title") or "").strip()
        photo = chat_info.get("photo")
        if isinstance(photo, dict):
            file_id = (photo.get("big_file_id") or photo.get("small_file_id") or "").strip()
            if file_id:
                file_path = _tg_get_file_path(token, file_id) or ""

    meta = {"title": title, "file_path": file_path}
    cache.set(key, meta, timeout=CHANNEL_META_CACHE_TTL)
    return meta


def channel_photo_bytes(*, cfg: Any) -> tuple[bytes, str] | None:
    """Download community channel avatar bytes via Bot API (no token in client URL)."""
    chat = parse_community_channel(getattr(cfg, "community_url", None))
    token = (getattr(cfg, "bot_token", None) or "").strip()
    if not chat or not token:
        return None

    meta = fetch_channel_meta(token=token, chat=chat)
    file_path = (meta.get("file_path") or "").strip()
    if not file_path:
        return None

    url = f"{TG_API}/file/bot{token}/{file_path}"
    try:
        with httpx.Client(timeout=12.0) as client:
            response = client.get(url)
            response.raise_for_status()
            content_type = response.headers.get("content-type") or "image/jpeg"
            return response.content, content_type.split(";")[0].strip()
    except httpx.HTTPError as exc:
        logger.info("channel_photo download failed: %s", exc)
        return None


def channel_subscription_status(*, cfg: Any, telegram_id: int | None) -> dict[str, Any] | None:
    """Return membership payload or None when community channel is not configured.

    ``checkable`` is True only when Bot API getChatMember succeeded — unverifiable
    membership must not be treated as "not subscribed" for prompting.
    """
    channel_url = normalize_telegram_channel_url(getattr(cfg, "community_url", None))
    chat = parse_community_channel(getattr(cfg, "community_url", None))
    if not channel_url or not chat:
        return None

    subscribed = False
    checkable = False
    channel_title = ""
    channel_photo_url = ""
    token = (getattr(cfg, "bot_token", None) or "").strip()
    if token:
        meta = fetch_channel_meta(token=token, chat=chat)
        channel_title = meta.get("title") or ""
        if meta.get("file_path"):
            # Same-origin proxy — never expose bot token to the Mini App.
            channel_photo_url = "/api/public/channel-photo"

        if telegram_id:
            member = _tg_get_chat_member(token, chat, int(telegram_id))
            if member is not None:
                checkable = True
                subscribed = is_telegram_chat_member(str(member.get("status") or ""))

    return {
        "subscribed": subscribed,
        "checkable": checkable,
        "channel_url": channel_url,
        "channel_title": channel_title,
        "channel_photo_url": channel_photo_url,
    }
