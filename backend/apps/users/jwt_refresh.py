import datetime
import jwt
import uuid
from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth import get_user_model
from django.views.decorators.http import require_POST
from urllib.parse import urlparse

User = get_user_model()

JWT_SECRET = settings.JWT_SECRET
JWT_ALGORITHM = 'HS256'
ACCESS_TOKEN_LIFETIME = 60 * 15  # 15 minutes
REFRESH_TOKEN_LIFETIME = 60 * 60 * 24 * 7  # 7 days
REFRESH_COOKIE_PATH = '/api/v1/users/refresh/'
LEGACY_REFRESH_COOKIE_PATH = '/api/users/refresh/'


def create_access_token(user):
    payload = {
        'user_id': user.id,
        'telegram_id': user.telegram_id,
        'exp': datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=ACCESS_TOKEN_LIFETIME),
        'type': 'access',
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def create_refresh_token(user):
    payload = {
        'user_id': user.id,
        'jti': str(uuid.uuid4()),
        'exp': datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=REFRESH_TOKEN_LIFETIME),
        'type': 'refresh',
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def decode_token(token, token_type='access'):
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        if payload.get('type') != token_type:
            return None
        if token_type == 'refresh' and payload.get('jti'):
            if cache.get(f"rt_blacklist:{payload['jti']}"):
                return None
        return payload
    except Exception:
        return None


def set_auth_cookies(response, access_token, refresh_token=None):
    """Set JWT tokens as httpOnly secure cookies on the response."""
    is_secure = not settings.DEBUG

    response.set_cookie(
        'access_token',
        access_token,
        max_age=ACCESS_TOKEN_LIFETIME,
        httponly=True,
        secure=is_secure,
        samesite='Lax',
        path='/',
    )
    if refresh_token:
        response.set_cookie(
            'refresh_token',
            refresh_token,
            max_age=REFRESH_TOKEN_LIFETIME,
            httponly=True,
            secure=is_secure,
            samesite='Strict',
            path=REFRESH_COOKIE_PATH,
        )


def clear_auth_cookies(response):
    """Remove JWT cookies from the response."""
    response.delete_cookie('access_token', path='/')
    # Clear both v1 and legacy cookie scopes for safe migration.
    response.delete_cookie('refresh_token', path=REFRESH_COOKIE_PATH)
    response.delete_cookie('refresh_token', path=LEGACY_REFRESH_COOKIE_PATH)


@csrf_exempt
@require_POST
def refresh_token_view(request):
    # Validate Origin header to prevent cross-origin refresh abuse
    origin = request.headers.get('Origin')
    if origin:
        allowed_origins = set(settings.CSRF_TRUSTED_ORIGINS or [])
        if getattr(settings, 'WEBAPP_URL', None):
            allowed_origins.add(settings.WEBAPP_URL.rstrip('/'))

        origin_host = urlparse(origin).hostname
        allowed_hosts = set(settings.ALLOWED_HOSTS or [])
        host_allowed = ('*' in allowed_hosts) or (origin_host in allowed_hosts if origin_host else False)

        if not any(origin == o for o in allowed_origins) and not host_allowed:
            return JsonResponse({'success': False, 'error': 'Invalid origin'}, status=403)

    # Read refresh token from httpOnly cookie
    refresh_token = request.COOKIES.get('refresh_token')

    if not refresh_token:
        return JsonResponse({'success': False, 'error': 'No refresh token'}, status=401)
    payload = decode_token(refresh_token, token_type='refresh')
    if not payload:
        resp = JsonResponse({'success': False, 'error': 'Invalid refresh token'}, status=401)
        clear_auth_cookies(resp)
        return resp
    try:
        user = User.objects.get(id=payload['user_id'])
    except User.DoesNotExist:
        resp = JsonResponse({'success': False, 'error': 'User not found'}, status=401)
        clear_auth_cookies(resp)
        return resp
    # Reject deactivated users — prevents stale refresh tokens from minting new access tokens
    if not user.is_active:
        resp = JsonResponse({'success': False, 'error': 'Account deactivated'}, status=401)
        clear_auth_cookies(resp)
        return resp
    access_token = create_access_token(user)
    new_refresh = create_refresh_token(user)
    
    jti = payload.get('jti')
    if jti:
        cache.set(f"rt_blacklist:{jti}", 1, REFRESH_TOKEN_LIFETIME)
        
    resp = JsonResponse({'success': True})
    set_auth_cookies(resp, access_token, refresh_token=new_refresh)
    return resp
