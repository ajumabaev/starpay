"""Realtime Mini App presence (Redis). Online ≈ SSE or recent analytics touch."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from .event_bus import get_redis

logger = logging.getLogger(__name__)

PRESENCE_TTL_SECONDS = 120
ONLINE_ZSET = "starpay:presence:online"
USER_KEY_PREFIX = "starpay:presence:user:"

# Event types that refresh presence (not page_leave).
PRESENCE_TOUCH_EVENTS = frozenset({"session_start", "page_view", "heartbeat"})
PRESENCE_LEAVE_EVENTS = frozenset({"page_leave"})


def _user_key(user_id: int) -> str:
    return f"{USER_KEY_PREFIX}{int(user_id)}"


def _notify_ops_presence_changed(user_id: int) -> None:
    """Tell Console a customer's online flag flipped. Never raises."""
    try:
        from .event_bus import schedule_ops_customer_changed

        schedule_ops_customer_changed(int(user_id))
    except Exception:
        logger.debug("presence_ops_notify_failed", extra={"user_id": user_id}, exc_info=True)


def touch_presence(user_id: int, *, source: str = "analytics") -> None:
    """Mark user online and refresh TTL. Never raises."""
    uid = int(user_id or 0)
    if uid <= 0:
        return
    now = time.time()
    payload = json.dumps({"source": (source or "analytics")[:32], "ts": now}, default=str)
    try:
        client = get_redis()
        was_online = bool(client.exists(_user_key(uid)))
        pipe = client.pipeline()
        pipe.setex(_user_key(uid), PRESENCE_TTL_SECONDS, payload)
        pipe.zadd(ONLINE_ZSET, {str(uid): now})
        pipe.zremrangebyscore(ONLINE_ZSET, 0, now - PRESENCE_TTL_SECONDS)
        pipe.execute()
        if not was_online:
            _notify_ops_presence_changed(uid)
    except Exception:
        logger.debug("presence_touch_failed", extra={"user_id": uid}, exc_info=True)


def mark_offline(user_id: int) -> None:
    """Remove user from the online set. Never raises."""
    uid = int(user_id or 0)
    if uid <= 0:
        return
    try:
        client = get_redis()
        was_online = bool(client.exists(_user_key(uid)))
        pipe = client.pipeline()
        pipe.delete(_user_key(uid))
        pipe.zrem(ONLINE_ZSET, str(uid))
        pipe.execute()
        if was_online:
            _notify_ops_presence_changed(uid)
    except Exception:
        logger.debug("presence_offline_failed", extra={"user_id": uid}, exc_info=True)


def is_online(user_id: int) -> bool:
    uid = int(user_id or 0)
    if uid <= 0:
        return False
    try:
        return bool(get_redis().exists(_user_key(uid)))
    except Exception:
        return False


def online_map(user_ids) -> dict[int, bool]:
    """Batch online flags via Redis pipeline EXISTS. Redis errors → all False."""
    ids: list[int] = []
    seen: set[int] = set()
    for raw in user_ids or []:
        try:
            uid = int(raw or 0)
        except (TypeError, ValueError):
            continue
        if uid <= 0 or uid in seen:
            continue
        seen.add(uid)
        ids.append(uid)
    if not ids:
        return {}
    try:
        client = get_redis()
        pipe = client.pipeline()
        for uid in ids:
            pipe.exists(_user_key(uid))
        flags = pipe.execute()
        return {uid: bool(flag) for uid, flag in zip(ids, flags or [])}
    except Exception:
        logger.debug("presence_online_map_failed", extra={"count": len(ids)}, exc_info=True)
        return {uid: False for uid in ids}


def get_presence(user_id: int) -> dict[str, Any] | None:
    uid = int(user_id or 0)
    if uid <= 0:
        return None
    try:
        raw = get_redis().get(_user_key(uid))
        if not raw:
            return None
        data = json.loads(raw)
        if not isinstance(data, dict):
            return None
        return {
            "online": True,
            "source": str(data.get("source") or ""),
            "last_seen_ts": float(data.get("ts") or 0),
        }
    except Exception:
        return None


def list_online(*, limit: int = 200) -> list[dict[str, Any]]:
    """Return online users newest-first (within TTL window)."""
    lim = max(1, min(int(limit or 200), 500))
    now = time.time()
    cutoff = now - PRESENCE_TTL_SECONDS
    try:
        client = get_redis()
        client.zremrangebyscore(ONLINE_ZSET, 0, cutoff)
        rows = client.zrevrangebyscore(ONLINE_ZSET, now, cutoff, start=0, num=lim, withscores=True)
    except Exception:
        logger.debug("presence_list_failed", exc_info=True)
        return []

    out: list[dict[str, Any]] = []
    for member, score in rows or []:
        try:
            uid = int(member)
        except (TypeError, ValueError):
            continue
        info = get_presence(uid) or {}
        out.append(
            {
                "user_id": uid,
                "last_seen_ts": float(score or info.get("last_seen_ts") or 0),
                "source": str(info.get("source") or ""),
            }
        )
    return out


def apply_analytics_presence(user_id: int | None, event_types: list[str]) -> None:
    """Update presence from a batch of accepted analytics event types."""
    if not user_id:
        return
    types = {str(t or "") for t in event_types}
    if types & PRESENCE_LEAVE_EVENTS:
        mark_offline(int(user_id))
        return
    if types & PRESENCE_TOUCH_EVENTS:
        touch_presence(int(user_id), source="analytics")
        _touch_miniapp_activity(int(user_id))


# Persist durable last_miniapp_at at most once per this window (avoid write storms).
_MINIAPP_DB_TOUCH_SECONDS = 300


def _touch_miniapp_activity(user_id: int) -> None:
    """Refresh User.last_miniapp_at from live Mini App sessions (throttled)."""
    uid = int(user_id or 0)
    if uid <= 0:
        return
    from django.core.cache import cache
    from django.utils import timezone

    from .models import User

    key = f"starpay:miniapp_db_touch:{uid}"
    try:
        if not cache.add(key, "1", timeout=_MINIAPP_DB_TOUCH_SECONDS):
            return
    except Exception:
        # Cache down — still try a DB write; worst case more updates.
        pass
    try:
        User.objects.filter(pk=uid).update(last_miniapp_at=timezone.now())
    except Exception:
        logger.debug("miniapp_activity_touch_failed", extra={"user_id": uid}, exc_info=True)
