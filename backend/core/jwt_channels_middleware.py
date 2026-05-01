import logging
from django.conf import settings
from django.contrib.auth import get_user_model
from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.contrib.auth.models import AnonymousUser

User = get_user_model()

@database_sync_to_async
def get_user_from_token(token):
    try:
        from apps.users.jwt_refresh import decode_token
        payload = decode_token(token, token_type='access')
        if not payload:
            return AnonymousUser()
        try:
            user = User.objects.get(id=payload['user_id'])
            return user
        except User.DoesNotExist:
            return AnonymousUser()
    except Exception:
        return AnonymousUser()


@database_sync_to_async
def get_user_from_ticket(ticket: str):
    """
    Exchange a one-time WS ticket for its owner User.
    The ticket is deleted from the cache immediately (single use).
    Returns AnonymousUser if the ticket is missing, expired, or already used.
    """
    from django.core.cache import cache
    cache_key = f"ws_ticket:{ticket}"
    user_id = cache.get(cache_key)
    if not user_id:
        return AnonymousUser()
    cache.delete(cache_key)  # one-time use
    try:
        return User.objects.get(id=user_id)
    except User.DoesNotExist:
        return AnonymousUser()


class JWTAuthMiddleware(BaseMiddleware):
    async def __call__(self, scope, receive, send):
        try:
            from urllib.parse import parse_qs
            query_string = scope.get('query_string', b'').decode()
            params = parse_qs(query_string)

            ticket = params.get('ticket', [None])[0]
            token  = params.get('token',  [None])[0]

            if ticket:
                # Preferred: one-time ticket — JWT never touches the URL
                scope['user'] = await get_user_from_ticket(ticket)
            elif token:
                # Legacy fallback: direct JWT in query string
                scope['user'] = await get_user_from_token(token)
            else:
                scope['user'] = AnonymousUser()
        except Exception:
            scope['user'] = AnonymousUser()

        return await super().__call__(scope, receive, send)
