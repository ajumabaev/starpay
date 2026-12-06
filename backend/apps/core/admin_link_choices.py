"""Admin ChoiceField options for AppConfig support / community / ops / proof chats."""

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
    """``{first} {last} · @{username}``, or name-only / ``@{username}`` fallbacks."""
    name = f"{(first_name or '').strip()} {(last_name or '').strip()}".strip()
    handle = (username or "").strip().lstrip("@")
    at = f"@{handle}" if handle else ""
    if name and at:
        return f"{name} · {at}"
    if name:
        return name
    return at


def _label_for_username(username: str) -> str:
    """Resolve ``{first} {last} · @{username}`` from clients, else ``@{username}``."""
    handle = (username or "").strip().lstrip("@")
    if not handle:
        return ""
    user = (
        User.objects.filter(is_superuser=False, telegram_username__iexact=handle)
        .only("telegram_username", "telegram_first_name", "telegram_last_name")
        .first()
    )
    if user is None:
        return _client_display_label(username=handle)
    return _client_display_label(
        first_name=user.telegram_first_name or "",
        last_name=user.telegram_last_name or "",
        username=user.telegram_username or handle,
    )


def _username_from_tme_url(url: str) -> str:
    chat = parse_community_channel(url) or resolve_telegram_chat_id(url) or ""
    if chat.startswith("@"):
        return chat[1:]
    return ""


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
        handle = _username_from_tme_url(current_url)
        label = _label_for_username(handle) if handle else current_url
        choices.insert(1, (current_url, label))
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
        choices.insert(1, (current_name, _label_for_username(current_name)))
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
    username = str(chat.get("username") or "").strip().lstrip("@")
    title = str(chat.get("title") or "").strip()
    first_name = str(chat.get("first_name") or "").strip()
    last_name = str(chat.get("last_name") or "").strip()
    chat_type = str(chat.get("type") or "").strip().lower()

    # Private user chats: same label style as Ops / Support.
    if chat_type == "private" or first_name or last_name:
        if username and not (first_name or last_name):
            label = _label_for_username(username)
        else:
            label = _client_display_label(
                first_name=first_name,
                last_name=last_name,
                username=username,
            )
        if username:
            return f"@{username}", label or f"@{username}", f"https://t.me/{username}"
        try:
            chat_id = int(chat.get("id") or 0)
        except (TypeError, ValueError):
            chat_id = 0
        storage = str(chat_id) if chat_id else (resolve_telegram_chat_id(chat_key) or chat_key)
        if not storage:
            return None
        return storage, label or storage, storage

    if username:
        # Prefer client registry when @ matches a known user.
        if User.objects.filter(is_superuser=False, telegram_username__iexact=username).exists():
            label = _label_for_username(username)
        else:
            label = f"{title} · @{username}" if title else f"@{username}"
        return f"@{username}", label, f"https://t.me/{username}"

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
            handle = storage[1:] if storage.startswith("@") else ""
            label = _label_for_username(handle) if handle else storage
            out.append((storage, label, url or storage))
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
    """Clients (same labels as Ops) + verified channel links."""
    choices: list[tuple[str, str]] = [_empty_choice()]
    seen: set[str] = {""}
    current = (getattr(cfg, "community_url", None) or "").strip() if cfg else ""

    # Same person list / label style as Support & Ops.
    for username, label in _client_username_rows():
        url = f"https://t.me/{username}"
        if url in seen:
            continue
        seen.add(url)
        choices.append((url, label))

    for _storage, label, url in _iter_verified_bot_chats(cfg):
        value = url if url.startswith("http") else normalize_telegram_channel_url(_storage) or url
        if not value or value in seen:
            continue
        seen.add(value)
        choices.append((value, label))

    if current and current not in seen:
        handle = _username_from_tme_url(current)
        label = _label_for_username(handle) if handle else current
        choices.insert(1, (current, label))
    return choices


def order_notify_chat_choices(*, cfg: AppConfigSingleton | None = None) -> list[tuple[str, str]]:
    """Clients (same labels as Ops) + verified chats — values are Bot API keys."""
    from .order_notify import normalize_order_notify_chat

    choices: list[tuple[str, str]] = [_empty_choice()]
    seen: set[str] = {""}
    current = normalize_order_notify_chat(getattr(cfg, "order_notify_chat", None) if cfg else "")

    # Same person list / label style as Ops alerts.
    for username, label in _client_username_rows():
        key = normalize_order_notify_chat(f"@{username}")
        if not key or key in seen:
            continue
        seen.add(key)
        choices.append((key, label))

    for storage, label, _url in _iter_verified_bot_chats(cfg):
        key = normalize_order_notify_chat(storage)
        if not key or key in seen:
            continue
        seen.add(key)
        choices.append((key, label))

    if current and current not in seen:
        handle = current[1:] if current.startswith("@") else ""
        label = _label_for_username(handle) if handle else current
        choices.insert(1, (current, label))
    return choices
