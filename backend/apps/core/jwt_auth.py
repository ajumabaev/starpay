"""JWT access/refresh cookies for Telegram WebApp sessions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import jwt
from django.conf import settings
from django.http import HttpRequest, HttpResponse

ACCESS_COOKIE = "starpay_access"
REFRESH_COOKIE = "starpay_refresh"
ACCESS_TTL_MINUTES = 30
REFRESH_TTL_DAYS = 7


def _secret() -> str:
    return settings.SECRET_KEY


def create_access_token(*, user_id: int, telegram_id: int | None) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "user_id": user_id,
        "telegram_id": telegram_id,
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=ACCESS_TTL_MINUTES),
    }
    return jwt.encode(payload, _secret(), algorithm="HS256")


def create_refresh_token(*, user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "user_id": user_id,
        "type": "refresh",
        "jti": str(uuid4()),
        "iat": now,
        "exp": now + timedelta(days=REFRESH_TTL_DAYS),
    }
    return jwt.encode(payload, _secret(), algorithm="HS256")


def decode_token(token: str, *, expected_type: str) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, _secret(), algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise ValueError("invalid token") from exc
    if payload.get("type") != expected_type:
        raise ValueError("invalid token type")
    return payload


def _cookie_secure() -> bool:
    return not getattr(settings, "DEBUG", False)


def set_auth_cookies(response: HttpResponse, *, access: str, refresh: str) -> None:
    secure = _cookie_secure()
    response.set_cookie(
        ACCESS_COOKIE,
        access,
        max_age=ACCESS_TTL_MINUTES * 60,
        httponly=True,
        samesite="Lax",
        secure=secure,
        path="/",
    )
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        max_age=REFRESH_TTL_DAYS * 24 * 60 * 60,
        httponly=True,
        # Lax: Telegram WebView / tunnel same-site refreshes are more reliable than Strict.
        samesite="Lax",
        secure=secure,
        path="/api/auth/refresh",
    )


def clear_auth_cookies(response: HttpResponse) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path="/api/auth/refresh")


def extract_access_token(request: HttpRequest) -> str | None:
    cookie = request.COOKIES.get(ACCESS_COOKIE)
    if cookie:
        return cookie
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None
