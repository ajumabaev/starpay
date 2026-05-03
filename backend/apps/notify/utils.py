from datetime import date, datetime
from decimal import Decimal

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer


def _sanitize_payload(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: _sanitize_payload(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_payload(v) for v in value]
    return value


def send_notify(user_id, payload: dict):
    channel_layer = get_channel_layer()
    sanitized_payload = _sanitize_payload(payload)
    async_to_sync(channel_layer.group_send)(
        f"user_{user_id}",
        {"type": "notify", "payload": sanitized_payload}
    )
