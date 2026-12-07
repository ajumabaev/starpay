"""Per-user domain event fan-out via Redis pub/sub."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

import redis
from django.conf import settings

logger = logging.getLogger(__name__)

_redis: redis.Redis | None = None


def get_redis() -> redis.Redis:
    global _redis
    if _redis is None:
        _redis = redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
    return _redis


def user_events_channel(user_id: int) -> str:
    return f"starpay:events:user:{user_id}"


def leaderboard_events_channel() -> str:
    """Fan-out when ranks may have changed (all online SSE clients subscribe)."""
    return "starpay:events:leaderboard"


def _publish_channel(channel: str, event: str, *, data: dict | None = None) -> None:
    wire = {
        "event": str(event).strip(),
        "data": dict(data or {}),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    get_redis().publish(channel, json.dumps(wire, default=str))


def publish_leaderboard_updated(*, order_id: str | None = None) -> None:
    """Notify all connected clients that leaderboard SQL may be stale. Never raises."""
    from .domain_events import LEADERBOARD_UPDATED

    payload: dict = {}
    if order_id:
        payload["order_id"] = order_id
    try:
        _publish_channel(leaderboard_events_channel(), LEADERBOARD_UPDATED, data=payload)
    except Exception:
        logger.debug("publish_leaderboard_updated_failed", exc_info=True)


def publish_user_event(user_id: int, event: str, *, data: dict | None = None) -> None:
    """Push a domain event to the user's SSE channel. Never raises."""
    if not event or not str(event).strip():
        return
    try:
        _publish_channel(user_events_channel(user_id), event, data=data)
    except Exception:
        logger.debug("publish_user_event_failed", extra={"user_id": user_id, "event": event}, exc_info=True)
        return
    try:
        from .analytics import track_server_event

        track_server_event(user_id, event, data=data or {})
    except Exception:
        logger.debug("publish_user_event_analytics_failed", extra={"user_id": user_id, "event": event}, exc_info=True)
