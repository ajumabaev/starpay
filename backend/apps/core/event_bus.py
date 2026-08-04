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


def publish_user_event(user_id: int, event: str, *, data: dict | None = None) -> None:
    """Push a domain event to the user's SSE channel. Never raises."""
    if not event or not str(event).strip():
        return
    wire = {
        "event": str(event).strip(),
        "data": dict(data or {}),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        get_redis().publish(user_events_channel(user_id), json.dumps(wire, default=str))
    except Exception:
        logger.debug("publish_user_event_failed", extra={"user_id": user_id, "event": event}, exc_info=True)
        return
    try:
        from .analytics import track_server_event

        track_server_event(user_id, event, data=data or {})
    except Exception:
        logger.debug("publish_user_event_analytics_failed", extra={"user_id": user_id, "event": event}, exc_info=True)
