"""Admin ChoiceField options for AppConfig support / community URLs."""

from __future__ import annotations

from typing import Any

from .models import AppConfigSingleton, TaskDefinition, User
from .telegram_channel import (
    normalize_telegram_channel_url,
    parse_community_channel,
    resolve_telegram_chat_id,
    _tg_get_chat,
    _tg_get_chat_member,
    is_telegram_chat_member,
)


def _empty_choice() -> tuple[str, str]:
    return ("", "—")


def _client_display_label(*, first_name: str = "", last_name: str = "", username: str = "") -> str:
    """``{first} {last} · {username}``, or name-only / username-only fallbacks."""
    name = f"{(first_name or '').strip()} {(last_name or '').strip()}".strip()
    handle = (username or "").strip().lstrip("@")
    if name and handle:
        return f"{name} · {handle}"
    if name:
        return name
    return handle


def _client_username_rows() -> list[tuple[str, str]]:
    """Return [(username_without_at, label), ...] for non-superuser clients."""
    rows = (
        User.objects.filter(is_superuser=False)
        .exclude(telegram_username="")
        .order_by("telegram_username")
        .only("telegram_username", "telegram_first_name", "telegram_last_name")[:500]
    )
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for user in rows:
        username = (user.telegram_username or "").strip().lstrip("@")
        if not username or username.casefold() in seen:
            continue
        seen.add(username.casefold())
        label = _client_display_label(
            first_name=user.telegram_first_name or "",
            last_name=user.telegram_last_name or "",
            username=username,
        )
        out.append((username, label))
    return out


def support_url_choices(*, current: str = "") -> list[tuple[str, str]]:
    """Clients with a Telegram username → https://t.me/{username}."""
    choices: list[tuple[str, str]] = [_empty_choice()]
    seen: set[str] = {""}
    current_url = (current or "").strip()

    for username, label in _client_username_rows():
        url = f"https://t.me/{username}"
        if url in seen:
            continue
        seen.add(url)
        choices.append((url, label))

    if current_url and current_url not in seen:
        choices.insert(1, (current_url, current_url))
    return choices


def ops_alert_username_choices(*, current: str = "") -> list[tuple[str, str]]:
    """Clients → bare Telegram username (ops alert storage format)."""
    from .ops_alerts import normalize_ops_alert_username

    choices: list[tuple[str, str]] = [_empty_choice()]
    seen: set[str] = {""}
    current_name = normalize_ops_alert_username(current)

    for username, label in _client_username_rows():
        key = normalize_ops_alert_username(username)
        if not key or key.casefold() in seen:
            continue
        seen.add(key.casefold())
        choices.append((key, label))

    if current_name and current_name.casefold() not in seen:
        choices.insert(1, (current_name, _client_display_label(username=current_name)))
    return choices


def _candidate_channel_keys(cfg: AppConfigSingleton | None) -> list[str]:
    keys: list[str] = []
    seen: set[str] = set()

    def _add(raw: str | None) -> None:
        chat = resolve_telegram_chat_id(raw) or parse_community_channel(raw)
        if not chat or chat in seen:
            return
        seen.add(chat)
        keys.append(chat)

    if cfg is not None:
        _add(getattr(cfg, "community_url", None))
        _add(getattr(cfg, "order_notify_chat", None))

    task_rows = (
        TaskDefinition.objects.filter(
            metric=TaskDefinition.METRIC_CHANNEL_JOIN,
            is_enabled=True,
        )
        .only("metadata")
        .iterator()
    )
    for task in task_rows:
        meta = task.metadata if isinstance(task.metadata, dict) else {}
        _add(str(meta.get("channel_username") or meta.get("channel_url") or ""))

    return keys


def _channel_meta(chat: dict[str, Any], chat_key: str) -> tuple[str, str, str] | None:
    """Return (storage_key, label, t.me url) for a Bot API chat payload."""
    username = str(chat.get("username") or "").strip()
    title = str(chat.get("title") or "").strip()
    if username:
        storage = f"@{username}"
        label = f"@{username}"
        if title:
            label = f"{label} · {title}"
        return storage, label, f"https://t.me/{username}"
    try:
        chat_id = int(chat.get("id") or 0)
    except (TypeError, ValueError):
        chat_id = 0
    storage = str(chat_id) if chat_id else (resolve_telegram_chat_id(chat_key) or chat_key)
    if not storage:
        return None
    url = normalize_telegram_channel_url(chat_key) or normalize_telegram_channel_url(
        f"https://t.me/c/{str(chat_id).removeprefix('-100')}" if chat_id else ""
    )
    if not url and not storage:
        return None
    label = title or storage
    return storage, label, url or storage


def _bot_id(token: str) -> int:
    if not token:
        return 0
    from .telegram_channel import _tg_post

    me = _tg_post(token, "getMe", {})
    if not isinstance(me, dict):
        return 0
    try:
        return int(me.get("id") or 0)
    except (TypeError, ValueError):
        return 0


def _iter_verified_bot_chats(
    cfg: AppConfigSingleton | None,
) -> list[tuple[str, str, str]]:
    """Known chats where the bot is a member → (storage_key, label, url)."""
    token = (getattr(cfg, "bot_token", None) or "").strip() if cfg else ""
    bot_id = _bot_id(token)
    out: list[tuple[str, str, str]] = []
    seen: set[str] = set()

    for chat_key in _candidate_channel_keys(cfg):
        if not token or bot_id <= 0:
            storage = resolve_telegram_chat_id(chat_key) or chat_key
            url = normalize_telegram_channel_url(chat_key) or ""
            if not storage or storage in seen:
                continue
            seen.add(storage)
            out.append((storage, storage, url or storage))
            continue
        chat = _tg_get_chat(token, chat_key)
        if not chat:
            continue
        try:
            chat_id = int(chat.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if chat_id == 0:
            continue
        member = _tg_get_chat_member(token, str(chat_id), bot_id)
        status = str((member or {}).get("status") or "")
        if not member or not is_telegram_chat_member(status):
            continue
        meta = _channel_meta(chat, chat_key)
        if meta is None:
            continue
        storage, label, url = meta
        if storage in seen:
            continue
        seen.add(storage)
        out.append((storage, label, url))
    return out


def community_url_choices(*, cfg: AppConfigSingleton | None = None) -> list[tuple[str, str]]:
    """Channel/group links where the bot can be verified as a member (known candidates)."""
    choices: list[tuple[str, str]] = [_empty_choice()]
    seen: set[str] = {""}
    current = (getattr(cfg, "community_url", None) or "").strip() if cfg else ""

    for _storage, label, url in _iter_verified_bot_chats(cfg):
        value = url if url.startswith("http") else normalize_telegram_channel_url(_storage) or url
        if not value or value in seen:
            continue
        seen.add(value)
        choices.append((value, label))

    if current and current not in seen:
        choices.insert(1, (current, current))
    return choices


def order_notify_chat_choices(*, cfg: AppConfigSingleton | None = None) -> list[tuple[str, str]]:
    """Chats for order-notify select — values are Bot API chat keys (@user / -100…)."""
    from .order_notify import normalize_order_notify_chat

    choices: list[tuple[str, str]] = [_empty_choice()]
    seen: set[str] = {""}
    current = normalize_order_notify_chat(getattr(cfg, "order_notify_chat", None) if cfg else "")

    for storage, label, _url in _iter_verified_bot_chats(cfg):
        key = normalize_order_notify_chat(storage)
        if not key or key in seen:
            continue
        seen.add(key)
        choices.append((key, label))

    if current and current not in seen:
        choices.insert(1, (current, current))
    return choices
