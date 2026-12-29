import logging

from django.conf import settings
from django.core.exceptions import DisallowedHost, PermissionDenied, SuspiciousOperation
from django.http import JsonResponse
from django.http.request import split_domain_port, validate_host

from .client_ip import client_ip
from .jwt_auth import decode_token, extract_access_token
from .rate_limit import allow_request

logger = logging.getLogger(__name__)


def _api_json(code: str, message: str, status: int) -> JsonResponse:
    return JsonResponse({"code": code, "client_message": message, "meta_safe": {}}, status=status)


def _invalid_api_host_response() -> JsonResponse:
    return _api_json(
        "INVALID_HOST",
        "Public host is not allowed. Set PUBLIC_ORIGIN in .env to your public URL and restart.",
        400,
    )


class ApiJsonErrorMiddleware:
    """Return JSON (never HTML debug pages) for failures under /api/."""

    def __init__(self, get_response):
        self.get_response = get_response

    def _reject_invalid_api_host(self, request) -> JsonResponse | None:
        if not request.path.startswith("/api/"):
            return None
        # Docker-internal callers (bot, Caddy health) use backend:8000 — not public Host headers.
        if (
            request.path.startswith("/api/health")
            or request.path.startswith("/api/ready")
            or request.path.startswith("/api/internal/")
        ):
            return None
        raw_host = request.META.get("HTTP_HOST", "")
        if not raw_host:
            return None
        domain, _port = split_domain_port(raw_host)
        if domain and not validate_host(domain, settings.ALLOWED_HOSTS):
            return _invalid_api_host_response()
        return None

    def __call__(self, request):
        invalid_host = self._reject_invalid_api_host(request)
        if invalid_host is not None:
            return invalid_host

        try:
            response = self.get_response(request)
        except DisallowedHost:
            if request.path.startswith("/api/"):
                return _invalid_api_host_response()
            raise
        except PermissionDenied:
            if request.path.startswith("/api/"):
                return _api_json("FORBIDDEN", "Forbidden", 403)
            raise
        except SuspiciousOperation as exc:
            if request.path.startswith("/api/"):
                logger.warning("api_suspicious_operation", exc_info=exc)
                return _api_json("BAD_REQUEST", "Bad request", 400)
            raise

        if request.path.startswith("/api/"):
            content_type = response.get("Content-Type", "")
            if content_type.startswith("text/html"):
                status = response.status_code
                if status == 404:
                    return _api_json("NOT_FOUND", "Not found", 404)
                if status >= 500:
                    return _api_json("INTERNAL_ERROR", "Something went wrong", status)
                return _api_json("BAD_REQUEST", "Bad request", status)
        return response


class ApiRateLimitMiddleware:
    """Redis-backed rate limits — per-user for mutations, per-IP for reads."""

    LIMITS = {
        "auth": (120, 60),
        "money": (300, 60),
        "mutation": (600, 60),
        # Telegram getChatMember is external + expensive — keep checks modest.
        "task_check": (20, 60),
        "read": (2000, 60),
        "analytics": (180, 60),
        "sse_ticket": (60, 60),
        "default": (1200, 60),
    }

    SKIP_PREFIXES = (
        "/api/health",
        "/api/ready",
        "/api/sse/stream",
        "/api/internal/ops/events",
        "/api/webhooks/",
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def _bucket_name(self, path: str, method: str) -> str:
        p = path.lower().rstrip("/")
        if p.endswith("/health"):
            return ""
        if p.endswith("/sse/stream"):
            return ""
        if "/analytics/events" in p:
            return "analytics"
        if p.endswith("/sse/ticket"):
            return "sse_ticket"
        if method == "POST" and "/tasks/" in p and (p.endswith("/check") or p.endswith("/verify") or p.endswith("/bot-open")):
            return "task_check"
        if p.startswith("/api/auth") or p.startswith("/api/internal"):
            return "auth"
        money_markers = (
            "/wallet/",
            "/buy",
            "/open",
            "/complete",
            "/rewards/withdraw",
            "/orders",
            "/balance/topup",
            "/subscriptions",
            "/checkout",
            "/pay",
        )
        if method in {"POST", "PUT", "PATCH", "DELETE"}:
            if any(m in p for m in money_markers):
                return "money"
            return "mutation"
        return "read"

    def _rate_key(self, request, bucket_name: str) -> str:
        ip = client_ip(request)
        if bucket_name in {"money", "mutation", "analytics", "sse_ticket", "task_check"}:
            token = extract_access_token(request)
            if token:
                try:
                    payload = decode_token(token, expected_type="access")
                    user_id = payload.get("user_id")
                    if user_id:
                        return f"{bucket_name}:u:{user_id}"
                except ValueError:
                    pass
        return f"{bucket_name}:ip:{ip}"

    def __call__(self, request):
        if not request.path.startswith("/api/"):
            return self.get_response(request)
        if any(request.path.rstrip("/").startswith(prefix.rstrip("/")) for prefix in self.SKIP_PREFIXES):
            return self.get_response(request)

        bucket_name = self._bucket_name(request.path, request.method.upper())
        if not bucket_name:
            return self.get_response(request)

        max_requests, window_seconds = self.LIMITS.get(bucket_name, self.LIMITS["default"])
        key = self._rate_key(request, bucket_name)
        if not allow_request(key=key, max_requests=max_requests, window_seconds=window_seconds):
            return _api_json("RATE_LIMITED", "Too many requests", 429)
        return self.get_response(request)
