"""Webhook signature helpers (Whop Standard Webhooks, shared secrets)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from decimal import Decimal, InvalidOperation


def amounts_match(
    expected: Decimal | str | int | float,
    actual: Decimal | str | int | float | None,
    *,
    tolerance: Decimal = Decimal("0.02"),
) -> bool:
    """True when actual is within tolerance of expected (absolute)."""
    if actual is None:
        return False
    try:
        exp = Decimal(str(expected))
        act = Decimal(str(actual).replace(",", ".").strip())
    except (InvalidOperation, TypeError, ValueError):
        return False
    if exp < 0 or act < 0:
        return False
    return abs(exp - act) <= tolerance


def verify_standard_webhook(
    *,
    raw_body: str,
    headers: dict[str, str],
    secret: str,
    max_age_seconds: int = 300,
) -> bool:
    """
    Verify Standard Webhooks signature (used by Whop).

    Headers: webhook-id, webhook-timestamp, webhook-signature (v1,<b64>).
    Secret may be raw or ``whsec_…`` prefixed.
    """
    secret = (secret or "").strip()
    if not secret:
        return False

    # Normalize header keys (HTTP_WEBHOOK_ID vs webhook-id).
    normalized: dict[str, str] = {}
    for key, value in headers.items():
        k = key.lower().replace("_", "-")
        if k.startswith("http-"):
            k = k[5:]
        normalized[k] = value

    msg_id = (normalized.get("webhook-id") or "").strip()
    timestamp = (normalized.get("webhook-timestamp") or "").strip()
    signature_header = (normalized.get("webhook-signature") or "").strip()
    if not msg_id or not timestamp or not signature_header:
        return False

    try:
        ts = int(timestamp)
    except ValueError:
        return False
    if abs(int(time.time()) - ts) > max_age_seconds:
        return False

    key_bytes = _decode_webhook_secret(secret)
    signed = f"{msg_id}.{timestamp}.{raw_body}".encode("utf-8")
    digest = hmac.new(key_bytes, signed, hashlib.sha256).digest()
    expected_b64 = base64.b64encode(digest).decode("ascii")

    for part in signature_header.split(" "):
        part = part.strip()
        if not part:
            continue
        if "," in part:
            version, sig = part.split(",", 1)
            if version != "v1":
                continue
        else:
            sig = part
        if hmac.compare_digest(sig.strip(), expected_b64):
            return True
    return False


def _decode_webhook_secret(secret: str) -> bytes:
    raw = secret.strip()
    if raw.startswith("whsec_"):
        raw = raw[len("whsec_") :]
    try:
        return base64.b64decode(raw)
    except Exception:
        return raw.encode("utf-8")
