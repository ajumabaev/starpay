"""
Comprehensive Telegram API Rate Limiting System
Handles per-account queuing, global rate limiting, and adaptive delays
"""
from django.core.cache import cache
from django.utils import timezone
from datetime import timedelta
import time
import uuid
import logging

logger = logging.getLogger(__name__)


def _get_redis_client():
    """Return the raw redis.Redis client when django-redis is configured, else None."""
    try:
        from django.core.cache import cache as _cache
        return _cache.client.get_client()
    except AttributeError:
        return None


class TelegramRateLimiter:
    """
    Comprehensive rate limiter for Telegram API operations
    - Per-account operation queuing
    - Global request tracking
    - Adaptive delays based on operation type
    - Request history for analytics
    """
    
    # Rate limit constants
    GLOBAL_LIMITS = {
        'requests_per_minute': 100,  # Telegram's typical limit
        'requests_per_hour': 5000,
    }
    
    OPERATION_DELAYS = {
        'send_code_request': 5,      # 5 seconds between OTP requests
        'sign_in': 3,                # 3 seconds between auth attempts
        'get_me': 1,                 # 1 second for session checks
        'connect': 2,                # 2 seconds between connections
        'generic': 2,                # Default 2 second delay
    }
    
    @classmethod
    def get_global_key(cls):
        """Get cache key for global rate limit tracking"""
        return "tg_rate_limit_global"
    
    @classmethod
    def get_account_key(cls, account_id):
        """Get cache key for per-account rate limiting"""
        return f"tg_rate_limit_account_{account_id}"
    
    @classmethod
    def get_operation_key(cls, account_id, operation):
        """Get cache key for operation-specific limiting"""
        return f"tg_rate_limit_{account_id}_{operation}"
    
    @classmethod
    def check_and_wait(cls, account_id, operation='generic'):
        """
        Check if operation is allowed, wait if necessary.
        Returns wait time in seconds (0 if immediate).
        """
        operation_key = cls.get_operation_key(account_id, operation)
        delay = cls.OPERATION_DELAYS.get(operation, cls.OPERATION_DELAYS['generic'])
        
        # Check last operation time for this account/operation combo
        last_operation = cache.get(operation_key)
        now = timezone.now().timestamp()
        
        if last_operation is not None:
            elapsed = now - last_operation
            if elapsed < delay:
                wait_time = delay - elapsed
                logger.info("Rate limiter delaying Telegram operation")
                time.sleep(wait_time)
                return wait_time
        
        # Record this operation
        cache.set(operation_key, now, timeout=3600)  # Keep for 1 hour
        
        return 0
    
    @classmethod
    def check_global_limit(cls):
        """
        Check if global rate limit is reached.
        Returns (is_limited, requests_this_minute, requests_this_hour)
        """
        client = _get_redis_client()
        if client is not None:
            return cls._check_global_limit_redis(client)
        return cls._check_global_limit_list()

    @classmethod
    def _check_global_limit_redis(cls, client):
        """O(log N) sliding window via Redis ZSET."""
        key = cls.get_global_key()
        now = timezone.now().timestamp()
        minute_ago = now - 60
        hour_ago = now - 3600
        # Trim entries older than an hour in the same round-trip
        client.zremrangebyscore(key, '-inf', hour_ago)
        minute_count = int(client.zcount(key, minute_ago, '+inf'))
        hour_count = int(client.zcount(key, hour_ago, '+inf'))
        minute_limited = minute_count >= cls.GLOBAL_LIMITS['requests_per_minute']
        hour_limited = hour_count >= cls.GLOBAL_LIMITS['requests_per_hour']
        if minute_limited or hour_limited:
            logger.warning(
                "Global rate limit check - Minute: %d/%d, Hour: %d/%d",
                minute_count, cls.GLOBAL_LIMITS['requests_per_minute'],
                hour_count, cls.GLOBAL_LIMITS['requests_per_hour'],
            )
        return (minute_limited or hour_limited), minute_count, hour_count

    @classmethod
    def _check_global_limit_list(cls):
        """Fallback for LocMemCache (dev): list-based sliding window."""
        global_key = cls.get_global_key()
        now = timezone.now().timestamp()
        history = cache.get(global_key, [])
        recent_minute = [t for t in history if t > now - 60]
        recent_hour = [t for t in history if t > now - 3600]
        minute_limited = len(recent_minute) >= cls.GLOBAL_LIMITS['requests_per_minute']
        hour_limited = len(recent_hour) >= cls.GLOBAL_LIMITS['requests_per_hour']
        return (minute_limited or hour_limited), len(recent_minute), len(recent_hour)
    
    @classmethod
    def record_request(cls):
        """Record an API request in the global sliding-window history."""
        client = _get_redis_client()
        if client is not None:
            cls._record_request_redis(client)
        else:
            cls._record_request_list()

    @classmethod
    def _record_request_redis(cls, client):
        """O(log N): add timestamped entry to ZSET, trim old entries, set TTL."""
        key = cls.get_global_key()
        now = timezone.now().timestamp()
        # Unique member prevents concurrent writes from colliding on identical timestamps.
        client.zadd(key, {f"{now}:{uuid.uuid4().hex[:8]}": now})
        client.zremrangebyscore(key, '-inf', now - 3600)
        client.expire(key, 3700)  # slightly longer than one hour

    @classmethod
    def _record_request_list(cls):
        """Fallback list-based recorder for LocMemCache (dev)."""
        global_key = cls.get_global_key()
        now = timezone.now().timestamp()
        history = cache.get(global_key, [])
        history.append(now)
        history = [t for t in history if t > now - 3600]
        cache.set(global_key, history, timeout=3600)
    
    @classmethod
    def get_stats(cls):
        """Get current rate limit statistics."""
        client = _get_redis_client()
        if client is not None:
            return cls._get_stats_redis(client)
        return cls._get_stats_list()

    @classmethod
    def _get_stats_redis(cls, client):
        key = cls.get_global_key()
        now = timezone.now().timestamp()
        minute_ago = now - 60
        hour_ago = now - 3600
        client.zremrangebyscore(key, '-inf', hour_ago)
        minute_count = int(client.zcount(key, minute_ago, '+inf'))
        hour_count = int(client.zcount(key, hour_ago, '+inf'))
        return {
            'requests_minute': minute_count,
            'requests_hour': hour_count,
            'limit_minute': cls.GLOBAL_LIMITS['requests_per_minute'],
            'limit_hour': cls.GLOBAL_LIMITS['requests_per_hour'],
            'minute_percentage': (minute_count / cls.GLOBAL_LIMITS['requests_per_minute']) * 100,
            'hour_percentage': (hour_count / cls.GLOBAL_LIMITS['requests_per_hour']) * 100,
        }

    @classmethod
    def _get_stats_list(cls):
        global_key = cls.get_global_key()
        now = timezone.now().timestamp()
        history = cache.get(global_key, [])
        minute_count = len([t for t in history if t > now - 60])
        hour_count = len([t for t in history if t > now - 3600])
        return {
            'requests_minute': minute_count,
            'requests_hour': hour_count,
            'limit_minute': cls.GLOBAL_LIMITS['requests_per_minute'],
            'limit_hour': cls.GLOBAL_LIMITS['requests_per_hour'],
            'minute_percentage': (minute_count / cls.GLOBAL_LIMITS['requests_per_minute']) * 100,
            'hour_percentage': (hour_count / cls.GLOBAL_LIMITS['requests_per_hour']) * 100,
        }
    
    @classmethod
    def clear_account_limits(cls, account_id):
        """Clear all rate limits for an account (useful after reauth)"""
        # Clear all operation keys for this account
        for operation in cls.OPERATION_DELAYS.keys():
            operation_key = cls.get_operation_key(account_id, operation)
            cache.delete(operation_key)
        logger.info("Rate limits cleared for account")


def rate_limited(operation='generic', max_retries=3):
    """
    Decorator to apply rate limiting to Telegram operations.
    Handles waiting, global limits, and retries.
    """
    def decorator(func):
        def wrapper(account_id, *args, **kwargs):
            retries = 0
            while retries < max_retries:
                try:
                    # Check global limit
                    is_limited, min_req, hour_req = TelegramRateLimiter.check_global_limit()
                    if is_limited:
                        logger.warning(f"Global rate limit reached. Retrying... ({retries + 1}/{max_retries})")
                        wait_time = 10 * (retries + 1)  # Exponential backoff: 10, 20, 30 seconds
                        time.sleep(wait_time)
                        retries += 1
                        continue
                    
                    # Wait for per-account operation limit
                    TelegramRateLimiter.check_and_wait(account_id, operation)
                    
                    # Execute operation
                    result = func(account_id, *args, **kwargs)
                    
                    # Record successful request
                    TelegramRateLimiter.record_request()
                    
                    return result
                
                except Exception:
                    logger.exception("Error in rate-limited Telegram operation")
                    retries += 1
                    if retries >= max_retries:
                        raise
                    
                    wait_time = 5 * retries  # Simple backoff
                    time.sleep(wait_time)
        
        return wrapper
    return decorator
