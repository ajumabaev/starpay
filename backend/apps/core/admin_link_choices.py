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


def support_url_choices(*, current: str = "") -> list[tuple[str, str]]:
    """Clients with a Telegram username → https://t.me/{username}."""
    choices: list[tuple[str, str]] = [_empty_choice()]
    seen: set[str] = {""}
    current_url = (current or "").strip()

    rows = (
        User.objects.filter(is_superuser=False)
        .exclude(telegram_username="")
        .order_by("telegram_username")
        .only("telegram_username", "telegram_first_name", "telegram_last_name")[:500]
    )
    for user in rows:
        username = (user.telegram_username or "").strip().lstrip("@")
        if not username:
            continue
        url = f"https://t.me/{username}"
        if url in seen:
            continue
        seen.add(url)
        label = f"@{username}"
        name = f"{(user.telegram_first_name or '').strip()} {(user.telegram_last_name or '').strip()}".strip()
        if name:
            label = f"{label} · {name}"
        choices.append((url, label))

    if current_url and current_url not in seen:
        choices.insert(1, (current_url, current_url))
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


def _channel_choice_from_chat(chat: dict[str, Any], chat_key: str) -> tuple[str, str] | None:
    username = str(chat.get("username") or "").strip()
    title = str(chat.get("title") or "").strip()
    if username:
        url = f"https://t.me/{username}"
        label = f"@{username}"
        if title:
            label = f"{label} · {title}"
        return url, label
    url = normalize_telegram_channel_url(chat_key) or normalize_telegram_channel_url(
        f"https://t.me/c/{str(chat.get('id') or '').removeprefix('-100')}"
    )
    if not url:
        return None
    label = title or chat_key
    return url, label


def community_url_choices(*, cfg: AppConfigSingleton | None = None) -> list[tuple[str, str]]:
    """Channel/group links where the bot can be verified as a member (known candidates)."""
    choices: list[tuple[str, str]] = [_empty_choice()]
    seen: set[str] = {""}
    current = (getattr(cfg, "community_url", None) or "").strip() if cfg else ""

    token = (getattr(cfg, "bot_token", None) or "").strip() if cfg else ""
    bot_id = 0
    if token:
        from .telegram_channel import _tg_post

        me = _tg_post(token, "getMe", {})
        if isinstance(me, dict):
            try:
                bot_id = int(me.get("id") or 0)
            except (TypeError, ValueError):
                bot_id = 0

    for chat_key in _candidate_channel_keys(cfg):
        if not token or bot_id <= 0:
            url = normalize_telegram_channel_url(chat_key)
            if url and url not in seen:
                seen.add(url)
                choices.append((url, url))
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
        pair = _channel_choice_from_chat(chat, chat_key)
        if pair is None:
            continue
        url, label = pair
        if url in seen:
            continue
        seen.add(url)
        choices.append((url, label))

    if current and current not in seen:
        choices.insert(1, (current, current))
    return choices
