import functools
import time
from typing import Callable

from django.core.cache import cache
from django.http import JsonResponse
from django.utils.translation import gettext_lazy as _

# Helper: get client IP from request

def get_client_ip(request):
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0]
    else:
        ip = request.META.get('REMOTE_ADDR')
    return ip

# Rate limit decorator

def rate_limit(key_func, limit: int, period: int, block_time: int = 0, cooldown: int = 0, error_msg: str | None = None):
    """
    key_func: function(request) -> str (unique key per user/IP)
    limit: max requests per period
    period: period in seconds
    block_time: seconds to block after exceeding limit (0 = no block)
    cooldown: seconds to wait after each failed attempt (0 = no cooldown)
    error_msg: custom error message
    """
    def format_error(message: str | None, seconds: int) -> str:
        if not message:
            return str(_("Too many requests. Please try later."))
        try:
            return str(message) % {"seconds": seconds}
        except (ValueError, TypeError):
            return str(message)

    def decorator(view_func: Callable):
        @functools.wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            key = key_func(request)
            now = int(time.time())
            window = now // period
            count_key = f"rl:{key}:{view_func.__name__}:{window}"
            block_key = f"rlblock:{key}:{view_func.__name__}"
            cooldown_key = f"rlcool:{key}:{view_func.__name__}"

            # Blocked?
            if block_time and cache.get(block_key):
                return JsonResponse({"detail": format_error(error_msg, block_time or period)}, status=429)

            # Cooldown?
            if cooldown and cache.get(cooldown_key):
                return JsonResponse({"detail": format_error(error_msg, cooldown or period)}, status=429)

            count = cache.get(count_key, 0)
            if count >= limit:
                if block_time:
                    cache.set(block_key, 1, timeout=block_time)
                return JsonResponse({"detail": format_error(error_msg, period)}, status=429)
            try:
                cache.incr(count_key)
            except ValueError:
                cache.set(count_key, 1, timeout=period)
            try:
                resp = view_func(request, *args, **kwargs)
                return resp
            except Exception:
                # On failure, set cooldown
                if cooldown:
                    cache.set(cooldown_key, 1, timeout=cooldown)
                raise
        return _wrapped
    return decorator

# Key functions

def ip_key(request):
    return get_client_ip(request)

def user_or_ip_key(request):
    if hasattr(request, 'user') and request.user.is_authenticated:
        return f"user:{request.user.id}"
    return get_client_ip(request)
