import json
import logging
import uuid

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.http import HttpRequest, JsonResponse
from django.utils.translation import gettext_lazy as _
from ninja import Router, Response
from core.rate_limiter import rate_limit, ip_key, user_or_ip_key
from core.telegram_auth import validate_telegram_init_data, parse_tg_user

from .schemas import UserMeOut, TgLoginIn, TgLoginOut

logger = logging.getLogger(__name__)
User = get_user_model()

router = Router(tags=["Users"])


@router.get("/me/", response={200: UserMeOut, 401: dict})
@rate_limit(user_or_ip_key, limit=120, period=60)
def get_me(request: HttpRequest):
    """GET /api/users/me/ — returns the current user's profile."""
    user = request.user
    return Response({
        "id": user.id,
        "username": str(user.telegram_id),
        "is_active": user.is_active
    }, status=200)


@router.post("/tg-login/", response=TgLoginOut, auth=None)
@rate_limit(ip_key, limit=7, period=60, block_time=600, cooldown=5, error_msg=str(_("Too many login attempts. Please wait.")))
def tg_login(request: HttpRequest, data: TgLoginIn):
    """
    POST /api/users/tg-login/
    Validates Telegram WebApp initData (HMAC + auth_date freshness) then issues JWT tokens.
    """
    init_data = data.initData.strip()
    if not init_data:
        return TgLoginOut(success=False, error=str(_("Empty initData.")))

    params = validate_telegram_init_data(init_data)
    if params is None:
        return TgLoginOut(success=False, error=str(_("Invalid or expired initData.")))

    try:
        user_data = parse_tg_user(params)
        telegram_id = user_data.get('id')
        if not telegram_id:
            return TgLoginOut(success=False, error=str(_("No user ID in initData.")))

        user, created = User.objects.get_or_create(telegram_id=telegram_id)

        # Sync language from Telegram initdata
        # We update it whenever the user logs in so their Telegram preference is reflected in the DB.
        from core.constants import Languages
        tg_lang_raw = user_data.get('language_code', '')
        lang = tg_lang_raw.split('-')[0].lower()
        valid_langs = {code for code, _ in Languages.CHOICES}
        
        if lang in valid_langs and user.language != lang:
            user.language = lang
            user.save(update_fields=['language'])
        
        from .jwt_refresh import create_access_token, create_refresh_token, set_auth_cookies
        access_token = create_access_token(user)
        refresh_token = create_refresh_token(user)

        logger.info("Telegram login completed")
        resp = JsonResponse({"success": True})
        set_auth_cookies(resp, access_token, refresh_token)
        return resp

    except Exception:
        logger.exception("Telegram login failed")
        return TgLoginOut(success=False, error=str(_("Server error during login.")))

@router.get("/ws-ticket/", response={200: dict, 401: dict})
@rate_limit(user_or_ip_key, limit=60, period=60)
def get_ws_ticket(request: HttpRequest):
    """
    GET /api/users/ws-ticket/ — issues a short-lived one-time WebSocket connection ticket.

    The frontend exchanges this ticket for a WS connection so that the JWT
    access token never appears in the URL (and therefore never in server logs).
    Ticket is valid for 30 seconds and deleted on first use.
    """
    ticket = uuid.uuid4().hex
    cache.set(f"ws_ticket:{ticket}", request.user.id, timeout=30)
    return Response({"ticket": ticket}, status=200)