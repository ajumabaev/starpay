import logging

from django.conf import settings
from django.contrib.auth import get_user_model

from core.telegram_auth import parse_tg_user, validate_telegram_init_data

logger = logging.getLogger(__name__)
User = get_user_model()


class JWTAuthMiddleware:
    """
    Reads JWT access token from httpOnly cookie (preferred) or Authorization header
    (for non-browser clients) and assigns request.user.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not getattr(request, 'user', None) or not request.user.is_authenticated:
            token = request.COOKIES.get('access_token')
            if not token:
                auth_header = request.headers.get('Authorization')
                if auth_header and auth_header.startswith('Bearer '):
                    token = auth_header.split(' ')[1]
            if token:
                from apps.users.jwt_refresh import decode_token
                payload = decode_token(token, token_type='access')
                if payload:
                    from django.core.cache import cache
                    cache_key = f"jwt_user:{payload['user_id']}"
                    user = cache.get(cache_key)
                    if user is None:
                        try:
                            user = User.objects.get(id=payload['user_id'])
                        except User.DoesNotExist:
                            user = None
                        # Cache for 30 s to reduce per-request DB hits.
                        # Deactivated users may be served for up to 30 s —
                        # acceptable given the tradeoff.
                        if user and user.is_active:
                            cache.set(cache_key, user, 30)
                    if user and user.is_active:
                        request.user = user

        return self.get_response(request)

class TelegramAuthMiddleware:
    """
    Authenticates requests carrying Telegram WebApp initData.
    
    - Reads the `X-Telegram-Init-Data` request header (set by apiClient.ts).
    - Validates the HMAC signature using BOT_TOKEN.
    - On success: upserts a User by telegram_id and sets request.user.
    - On failure or absence of the header: leaves request.user unchanged
      (anonymous — endpoint-level auth will reject it if needed).
    
    This middleware runs AFTER Django's standard AuthenticationMiddleware,
    so existing session-based users are not affected.
    """

    EXEMPT_PATHS = ('/admin/', '/api/v1/bad-gateway/', '/api/bad-gateway/')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Skip if already authenticated via session
        if not request.user.is_authenticated:
            init_data = request.headers.get('X-Telegram-Init-Data', '').strip()
            if init_data:
                user = self._authenticate(init_data)
                if user:
                    request.user = user

        return self.get_response(request)

    @staticmethod
    def _authenticate(init_data: str):
        """
        Validates Telegram initData (HMAC + auth_date freshness) via the shared
        core.telegram_auth utility, then upserts and returns the User.
        """
        params = validate_telegram_init_data(init_data)
        if params is None:
            return None
        try:
            user_data = parse_tg_user(params)
            telegram_id = user_data.get('id')
            if not telegram_id:
                return None

            user, created = User.objects.get_or_create(
                telegram_id=telegram_id,
                defaults={
                    'is_active': True,
                    'is_test': settings.DEBUG,
                },
            )
            if created:
                logger.info("Auto-created Telegram user")
            if not user.is_active:
                return None

            # Sync language and username from Telegram initdata on every request
            from core.constants import Languages
            lang = user_data.get('language_code', '').split('-')[0].lower()
            valid_langs = {code for code, _ in Languages.CHOICES}
            
            fields_to_update = []
            if lang in valid_langs and user.language != lang:
                user.language = lang
                fields_to_update.append('language')
            
            # Sync Telegram username
            tg_username = user_data.get('username')
            if user.telegram_username != tg_username:
                user.telegram_username = tg_username
                fields_to_update.append('telegram_username')
            
            if fields_to_update:
                user.save(update_fields=fields_to_update)

            return user
        except Exception:
            logger.exception("Telegram authentication middleware failed")
            return None


class UserLanguageMiddleware:
    """
    Activates the authenticated user's language (stored in DB) for every request.

    This ensures that:
    - Django admin panel renders in the admin user's preferred language.
    - All server-side translated strings (error messages, field labels) resolve
      in the correct language for the current user, not the server default.

    Must be placed AFTER JWTAuthMiddleware and TelegramAuthMiddleware in MIDDLEWARE
    so that request.user is already resolved when this middleware runs.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.utils import translation
        lang = None
        user = getattr(request, 'user', None)
        if user and user.is_authenticated:
            lang = getattr(user, 'language', None)

        if lang:
            translation.activate(lang)
            request.LANGUAGE_CODE = lang

        response = self.get_response(request)

        if lang:
            translation.deactivate()

        return response