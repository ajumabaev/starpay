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


def ops_events_channel() -> str:
    """Fan-out for the Console ops panel. Console must not subscribe to Redis itself."""
    return "starpay:events:ops"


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


def publish_ops_order_changed(order_id, status) -> None:
    """Notify ops SSE that an order changed. Never raises."""
    from .domain_events import OPS_ORDER_CHANGED

    try:
        _publish_channel(
            ops_events_channel(),
            OPS_ORDER_CHANGED,
            data={"order_id": str(order_id), "status": str(status or "")},
        )
    except Exception:
        logger.debug(
            "publish_ops_order_changed_failed",
            extra={"order_id": str(order_id), "status": str(status or "")},
            exc_info=True,
        )


def publish_ops_customer_changed(customer_id) -> None:
    """Notify ops SSE that a customer row changed. Never raises."""
    from .domain_events import OPS_CUSTOMER_CHANGED

    try:
        cid = int(customer_id)
    except (TypeError, ValueError):
        return
    try:
        _publish_channel(
            ops_events_channel(),
            OPS_CUSTOMER_CHANGED,
            data={"customer_id": cid},
        )
    except Exception:
        logger.debug(
            "publish_ops_customer_changed_failed",
            extra={"customer_id": cid},
            exc_info=True,
        )


def _run_on_commit(callback) -> None:
    try:
        from django.db import transaction

        transaction.on_commit(callback)
    except Exception:
        try:
            callback()
        except Exception:
            logger.debug("ops_event_on_commit_failed", exc_info=True)


def schedule_ops_order_changed(order_id, status, *, customer_id=None) -> None:
    """Publish ops.order_changed after commit. Never raises."""
    oid = str(order_id)
    st = str(status or "")
    cid = customer_id

    def _publish() -> None:
        publish_ops_order_changed(oid, st)
        if cid is not None:
            publish_ops_customer_changed(cid)

    try:
        _run_on_commit(_publish)
    except Exception:
        logger.debug("schedule_ops_order_changed_failed", extra={"order_id": oid}, exc_info=True)


def schedule_ops_customer_changed(customer_id) -> None:
    """Publish ops.customer_changed after commit. Never raises."""
    cid = customer_id

    def _publish() -> None:
        publish_ops_customer_changed(cid)

    try:
        _run_on_commit(_publish)
    except Exception:
        logger.debug(
            "schedule_ops_customer_changed_failed",
            extra={"customer_id": customer_id},
            exc_info=True,
        )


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
