"""Cryptography helpers — encryption at rest, HMAC tickets, constant-time checks."""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

logger = logging.getLogger(__name__)

_DEV_FERNET_PASSPHRASE = b"dev-only-fernet-passphrase"


def _derive_fernet_key(raw: str) -> bytes:
    material = raw.encode("utf-8")
    if len(raw) == 44:
        try:
            Fernet(material)
            return material
        except Exception:
            pass
    derived = base64.urlsafe_b64encode(hashlib.sha256(material).digest())
    return derived


def _fernet() -> Fernet:
    raw = (getattr(settings, "FERNET_KEY", "") or "").strip()
    if not raw:
        if getattr(settings, "DEBUG", True):
            raw = base64.urlsafe_b64encode(hashlib.sha256(_DEV_FERNET_PASSPHRASE).digest()).decode()
            logger.warning("FERNET_KEY missing — using dev-only derived key (never use in production)")
        else:
            raise ImproperlyConfigured("FERNET_KEY is required in production")
    return Fernet(_derive_fernet_key(raw))


def encrypt_text(value: str) -> str:
    """Encrypt secrets stored in DB (e.g. bot token)."""
    if not value:
        return ""
    return _fernet().encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_text(value: str) -> str:
    """Decrypt DB ciphertext; never logs the value or ciphertext."""
    if not value:
        return ""
    try:
        return _fernet().decrypt(value.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        logger.warning("decrypt_failed_invalid_token")
        return ""


def sse_signing_secret() -> str:
    """Domain-separated HMAC key for SSE tickets (not reused for JWT)."""
    material = getattr(settings, "SECRET_KEY", "")
    if not material:
        raise ImproperlyConfigured("SECRET_KEY is required")
    return hmac.new(b"starpay-sse-v1", material.encode("utf-8"), hashlib.sha256).hexdigest()


def sign_sse_ticket(payload: str, secret: str | None = None) -> str:
    """HMAC-SHA256 over payload (compare/verify only — never store ticket secrets in DB)."""
    key = (secret or sse_signing_secret()).encode("utf-8")
    return hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def issue_sse_ticket(user_id: int, *, ttl_seconds: int = 60, secret: str | None = None) -> str:
    """Build `user_id:expires:hmac` ticket. Hash/HMAC here — original need not be recoverable."""
    expires = int(time.time()) + max(1, int(ttl_seconds))
    payload = f"{int(user_id)}:{expires}"
    return f"{payload}:{sign_sse_ticket(payload, secret)}"


def verify_sse_ticket(ticket: str, secret: str | None = None) -> int | None:
    """Return user_id when ticket signature and expiry are valid."""
    parts = (ticket or "").strip().split(":")
    if len(parts) != 3:
        return None
    user_id_raw, expires_raw, signature = parts
    try:
        user_id = int(user_id_raw)
        expires = int(expires_raw)
    except ValueError:
        return None
    if expires < int(time.time()):
        return None
    payload = f"{user_id}:{expires}"
    expected = sign_sse_ticket(payload, secret)
    if not secrets.compare_digest(signature, expected):
        return None
    return user_id


def verify_internal_token(provided: str, expected: str) -> bool:
    """Constant-time compare for service-to-service auth headers."""
    if not provided or not expected:
        return False
    return secrets.compare_digest(provided.strip(), expected.strip())
