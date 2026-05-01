import logging
from django.contrib.auth.signals import user_logged_in, user_login_failed, user_logged_out
from django.dispatch import receiver, Signal
from django.utils import timezone
from django.core.cache import cache
import requests

logger = logging.getLogger('core.auth')

# Signal for alerting staff when the vault is locked or decryption fails
vault_alert = Signal()

def get_geo_location(ip):
    """Retrieve Country/City for an IP with a 30-day cache."""
    # Handle local and internal Docker network IPs
    if not ip or ip in ('127.0.0.1', '::1', 'localhost') or ip.startswith(('172.', '192.168.', '10.')):
        return "Internal Network"

    cache_key = f"geo_ip_{ip}"
    cached_geo = cache.get(cache_key)
    if cached_geo:
        return cached_geo

    try:
        # Using free ip-api.com (JSON)
        response = requests.get(f"http://ip-api.com/json/{ip}?fields=status,country,city", timeout=3)
        if response.status_code == 200:
            data = response.json()
            if data.get('status') == 'success':
                location = f"{data.get('city')}, {data.get('country')}"
                cache.set(cache_key, location, timeout=86400 * 30) # 30 days
                return location
    except Exception:
        pass
    
    return "Unknown Location"

def get_client_ip(request):
    """Get real client IP even behind proxy."""
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        return x_forwarded_for.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')

@receiver(user_logged_in)
def log_user_login(sender, request, user, **kwargs):
    ip = get_client_ip(request)
    geo = get_geo_location(ip)
    logger.info(f"AUDIT [Login Success]: User {user.telegram_id} Logged in from {geo}")

@receiver(user_login_failed)
def log_user_login_failed(sender, credentials, request, **kwargs):
    ip = get_client_ip(request)
    geo = get_geo_location(ip)
    username = credentials.get('username') or credentials.get('telegram_id')
    logger.warning(f"AUDIT [Login Failed]: Attempt for user {username} from {geo}")

@receiver(user_logged_out)
def log_user_logout(sender, request, user, **kwargs):
    if user:
        ip = get_client_ip(request)
        geo = get_geo_location(ip)
        logger.info(f"AUDIT [Logout]: User {user.telegram_id} Logged out from {geo}")
