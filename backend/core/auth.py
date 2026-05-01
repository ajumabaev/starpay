from ninja.security import HttpBearer
from apps.users.jwt_refresh import decode_token
from django.contrib.auth import get_user_model

User = get_user_model()


class CookieOrBearerAuth(HttpBearer):
    """
    Global auth: reads JWT from httpOnly cookie first, falls back to
    Authorization: Bearer header.  Returns the authenticated User or None.

    Applied as the default auth on NinjaAPI so every endpoint is protected
    unless explicitly marked with ``auth=None``.
    """

    def __call__(self, request):
        # Try cookie first (set by middleware already)
        if getattr(request, 'user', None) and request.user.is_authenticated:
            return request.user

        # Fallback: manual parse (in case middleware didn't run for Ninja)
        token = request.COOKIES.get('access_token')
        if not token:
            token = self._get_bearer_token(request)
        if token:
            user = self._authenticate_token(token)
            if user:
                request.user = user
                return user
        return None

    def authenticate(self, request, token):
        """Called by HttpBearer when Authorization header is present."""
        return self._authenticate_token(token)

    # ------------------------------------------------------------------
    @staticmethod
    def _get_bearer_token(request):
        auth = request.headers.get('Authorization', '')
        if auth.startswith('Bearer '):
            return auth.split(' ', 1)[1]
        return None

    @staticmethod
    def _authenticate_token(token):
        payload = decode_token(token, token_type='access')
        if not payload:
            return None
        try:
            return User.objects.get(id=payload['user_id'])
        except User.DoesNotExist:
            return None


global_auth = CookieOrBearerAuth()
