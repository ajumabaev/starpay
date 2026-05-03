import logging
import uuid

from apps.notify.utils import send_notify
from core.rate_limiter import ip_key, rate_limit, user_or_ip_key
from core.telegram_auth import parse_tg_user, validate_telegram_init_data
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.http import HttpRequest, JsonResponse
from django.utils.translation import gettext as _
from django.utils.translation import override as lang_override
from ninja import Router

from . import schemas
from .schemas import TgLoginIn, TgLoginOut, UserMeOut

logger = logging.getLogger(__name__)
User = get_user_model()

router = Router(tags=["Users"])


@router.get("/me/", response={200: UserMeOut, 401: dict})
@rate_limit(user_or_ip_key, limit=120, period=60)
def get_me(request: HttpRequest):
    """GET /api/users/me/ — returns the current user's profile."""
    user = request.user
    return 200, {
        "id": user.pk,
        "username": str(user.telegram_id),
        "is_active": user.is_active,
        "language": user.language,
    }


@router.post("/me/language/", response={200: dict, 400: dict})
@rate_limit(user_or_ip_key, limit=5, period=60)
def update_language(request: HttpRequest, data: schemas.LanguageUpdateIn):
    """POST /api/users/me/language/ — updates the current user's language preference."""
    from core.constants import Languages
    user = request.user
    
    valid_langs = {code for code, _ in Languages.CHOICES}
    new_lang = data.language.lower()
    
    if new_lang not in valid_langs:
        return 400, {"success": False, "error": str(_("Unsupported language."))}
        
    if user.language != new_lang:
        user.language = new_lang
        user.save(update_fields=["language"])
        
    return 200, {"success": True, "language": user.language}


@router.post("/tg-login/", response=TgLoginOut, auth=None)
@rate_limit(
    ip_key,
    limit=7,
    period=60,
    block_time=600,
    cooldown=5,
    error_msg=_("Too many login attempts. Please wait."),
)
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
        telegram_id = user_data.get("id")
        if not telegram_id:
            return TgLoginOut(success=False, error=str(_("No user ID in initData.")))

        user, created = User.objects.get_or_create(telegram_id=telegram_id)
        
        from apps.users.services import ensure_welcome_bonus
        ensure_welcome_bonus(user)

        update_fields = []
        needs_update = False

        # Sync language from Telegram ONLY if not already set,
        # so we don't overwrite manual preferences made in the web app
        from core.constants import Languages
        tg_lang_raw = user_data.get("language_code", "")
        lang = tg_lang_raw.split("-")[0].lower()
        valid_langs = {code for code, _ in Languages.CHOICES}

        if lang in valid_langs and user.language is None:
            user.language = lang
            update_fields.append("language")
            needs_update = True
            
        first_name = user_data.get("first_name")
        last_name = user_data.get("last_name")
        username = user_data.get("username")
        
        if first_name and user.telegram_first_name != first_name:
            user.telegram_first_name = first_name
            update_fields.append("telegram_first_name")
            needs_update = True
            
        if last_name and user.telegram_last_name != last_name:
            user.telegram_last_name = last_name
            update_fields.append("telegram_last_name")
            needs_update = True
            
        if username and user.telegram_username != username:
            user.telegram_username = username
            update_fields.append("telegram_username")
            needs_update = True

        if not user.referral_code:
            update_fields.append("referral_code")
            needs_update = True

        if needs_update:
            user.save(update_fields=update_fields)

        from django.contrib.auth.models import update_last_login

        update_last_login(None, user)

        from .jwt_refresh import (
            create_access_token,
            create_refresh_token,
            set_auth_cookies,
        )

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
    # ...
    # (ticket logic)
    ticket = uuid.uuid4().hex
    cache.set(f"ws_ticket:{ticket}", request.user.id, timeout=30)
    return 200, {"ticket": ticket}


# COMMENTED OUT: Ranking system - for future use
# @router.get("/rankings/", response={200: schemas.LeaderboardsOut})
# def get_rankings(request: HttpRequest):
#     from .services import RankingsService
#     data = RankingsService.get_leaderboards()
#     me_rank = RankingsService.get_user_approx_rank(request.user.id)
#     return 200, {**data, 'me': me_rank}

# @router.get("/ranks/", response={200: schemas.RanksOut})
# def get_ranks(request: HttpRequest):
#     from apps.orders.rewards import get_percentage, SELF_PROGRESSION
#     from apps.orders.models import Order
#     from .services import RewardQueryService
#
#     count = Order.objects.filter(user=request.user, status='completed', is_reward_payout=False).count()
#     current_pct = get_percentage(count, SELF_PROGRESSION)
#     next_pct = get_percentage(count + 1, SELF_PROGRESSION) if count + 1 else current_pct
#
#     balances = RewardQueryService.get_user_balances(request.user)
#     return {
#         "completed_orders_count": count,
#         "current_percentage": current_pct,
#         "next_percentage": next_pct,
#         "claimable_self_stars": balances.get('self', 0)
#     }


@router.get("/referral/", response={200: schemas.ReferralOut})
def get_referral(request: HttpRequest):
    from apps.orders.models import Order, RewardEvent
    from constance import config
    from django.db.models import Sum

    from .services import RewardQueryService

    bot_username = config.TG_BOT_USERNAME
    if not bot_username:
        logger.warning("TG_BOT_USERNAME not configured in constance")

    balances = RewardQueryService.get_user_balances(request.user)
    referral_summary = RewardQueryService.get_user_referral_summary(request.user)
    
    referred_by_data = None
    if request.user.referred_by:
        referrer = request.user.referred_by
        claimable_invited = RewardEvent.objects.filter(
            beneficiary_user=request.user,
            source_user=request.user,
            status='claimable',
            reward_type__in=['invite_bonus', 'invited'],
        ).aggregate(total=Sum('stars_amount'))['total'] or 0
        current_user_orders = Order.objects.filter(
            user=request.user, status='completed', is_reward_payout=False
        ).count()
        referred_by_data = {
            "id": referrer.id,
            "telegram_id": str(referrer.telegram_id),
            "username": referrer.telegram_username,
            "first_name": referrer.telegram_first_name,
            "claimable_stars": claimable_invited,
            "completed_orders": current_user_orders,
            "max_orders": getattr(config, 'REFERRAL_INVITED_MAX_ORDERS', 8),
        }

    return {
        "referral_code": request.user.referral_code,
        "bot_username": bot_username,  # Will be empty string if not set
        "claimable_invited_stars": balances.get("invited", 0) + balances.get("invite_bonus", 0),
        "referred_by": referred_by_data,
        "referrer_max_pct": float(getattr(config, 'REFERRAL_REFERRER_MAX_PCT', 10.0)),
        "summary": referral_summary.get("summary"),
        "friends": referral_summary.get("friends", []),
    }


@router.post("/rewards/claim/", response={200: schemas.ClaimOut, 400: schemas.ClaimOut})
@rate_limit(
    user_or_ip_key,
    limit=1,
    period=10,
    error_msg=_("Please wait %(seconds)d seconds between claims."),
)
def claim_rewards(request: HttpRequest, payload: schemas.ClaimIn):
    from apps.orders.constants import OrderStatus
    from apps.orders.models import Order, RewardEvent
    from django.core.cache import cache
    from django.db import transaction

    user = request.user
    types_to_claim = payload.types
    invited_ids = payload.invited_ids
    username_from_frontend = payload.username

    from apps.automation.fragment.tasks import validate_username_task

    with lang_override(getattr(user, 'language', None) or 'en'):
        # Validate username from frontend
        if not username_from_frontend or not username_from_frontend.strip():
            return 400, {
                "total_claimed": 0,
                "claimed": {"self": 0, "invited": 0, "referral": 0, "invite_bonus": 0},
                "payout_order_id": None,
                "error": str(_("Please provide your Telegram username to claim rewards."))
            }

        try:
            with transaction.atomic():
                qs = RewardEvent.objects.filter(
                    beneficiary_user=user, status="claimable", reward_type__in=types_to_claim
                ).select_for_update()

                from django.db.models import Q
                if invited_ids is not None:
                    qs = qs.filter(
                        Q(reward_type__in=["referral", "invited", "invite_bonus"], source_user_id__in=invited_ids)
                        | ~Q(reward_type__in=["referral", "invited", "invite_bonus"])
                    )

                events = list(qs)

                claimed_breakdown = {"self": 0, "invited": 0, "referral": 0, "invite_bonus": 0}
                total_claimed = 0

                from django.core.exceptions import ValidationError

                for ev in events:
                    try:
                        ev.clean()
                        
                        # Invite bonuses are only claimable after the bonus owner has completed at least 5 real orders.
                        if ev.reward_type == 'invite_bonus':
                            order_owner = ev.beneficiary_user if ev.beneficiary_user == ev.source_user else ev.source_user
                            completed_count = Order.objects.filter(
                                user=order_owner,
                                status='completed',
                                is_reward_payout=False
                            ).count()
                            if completed_count < 5:
                                if ev.beneficiary_user == ev.source_user:
                                    error_text = _("You must complete at least 5 orders.")
                                else:
                                    friend_name = ev.source_user.get_display_name()
                                    error_text = _("%(name)s must complete at least 5 orders.") % {
                                        "name": friend_name,
                                    }
                                return 400, {
                                    "total_claimed": 0,
                                    "claimed": claimed_breakdown,
                                    "payout_order_id": None,
                                    "error": str(error_text)
                                }
                            
                    except ValidationError:
                        # Log the technical detail for admins, but show generic error to user
                        logger.error(f"Validation failed for reward #{ev.id} during claim by user {user.pk}")
                        return 400, {
                            "total_claimed": 0,
                            "claimed": claimed_breakdown,
                            "payout_order_id": None,
                            "error": str(_("Invalid reward data. Please contact support."))
                        }
                    claimed_breakdown[ev.reward_type] += ev.stars_amount
                    total_claimed += ev.stars_amount

                if total_claimed < 50:
                    return 400, {
                        "total_claimed": 0,
                        "claimed": claimed_breakdown,
                        "payout_order_id": None,
                        "error": str(_("Minimum claim amount is %(amount)d stars.")) % {"amount": 50},
                    }

                # Normalize and validate username via cache or direct validation task.
                username_key = username_from_frontend.strip().lstrip('@').lower()
                validation = cache.get(f"validated_username:{username_key}")
                if not validation or not validation.get('recipient'):
                    try:
                        validation = validate_username_task(username_key)
                    except Exception:
                        return 400, {
                            "total_claimed": 0,
                            "claimed": {"self": 0, "invited": 0, "referral": 0, "invite_bonus": 0},
                            "payout_order_id": None,
                            "error": str(_("Please validate your Telegram username before claiming rewards."))
                        }

                recipient_dir_address = validation.get('recipient')
                if not recipient_dir_address:
                    return 400, {
                        "total_claimed": 0,
                        "claimed": {"self": 0, "invited": 0, "referral": 0, "invite_bonus": 0},
                        "payout_order_id": None,
                        "error": str(_("Invalid or unverified Telegram username. Please try again."))
                    }

                # Create payout order with validated recipient details.
                from apps.orders.models import Line, get_default_product_id
                from apps.products.models import Product
                from apps.wallet.constants import TransactionMethod, TransactionStatus
                from apps.wallet.models import Card, Transaction

                # Get product and pricing - matching regular create_order flow
                product = Product.get_star()
                price_per_star = product.price_uzs
                total_amount = round(price_per_star * total_claimed, 2)

                card = Card.get_active_round_robin()
                if not card:
                    return 400, {
                        "total_claimed": 0,
                        "claimed": {"self": 0, "invited": 0, "referral": 0, "invite_bonus": 0},
                        "payout_order_id": None,
                        "error": str(_("Payment method unavailable. Please try again later."))
                    }

                order = Order.objects.create(
                    user=user, status=OrderStatus.PROCESSING, is_reward_payout=True
                )
                Line.objects.create(
                    order=order,
                    product_id=get_default_product_id(),
                    recipient_username=username_key,
                    recipient_address=recipient_dir_address,
                    data={
                        'recipient_username': username_key,
                        'recipient_address': recipient_dir_address,
                    },
                    quantity=total_claimed,
                    price=price_per_star,
                )

                # Create a wallet transaction for frontend display.
                Transaction.objects.bulk_create([
                    Transaction(
                        user=user,
                        order=order,
                        card=card,
                        amount=total_amount,
                        method=TransactionMethod.CARD,
                        status=TransactionStatus.COMPLETED,
                    )
                ])

                # Schedule payout immediately
                from core.scheduler import schedule_buy_stars

                schedule_buy_stars(order.pk)

                # Mark reward events as pending until the payout order actually completes.
                for ev in events:
                    ev.status = "pending"
                    ev.payout_order = order
                RewardEvent.objects.bulk_update(events, ["status", "payout_order"])
                
                # Signal real-time refresh for referral balances and claimable rewards.
                send_notify(user.pk, {'dispatch': 'rewards_updated', 'silent': True})

        except Exception:
            logger.exception("Reward claim failed for user %s", user.pk)
            return 400, {
                "total_claimed": 0,
                "claimed": {"self": 0, "invited": 0, "referral": 0, "invite_bonus": 0},
                "payout_order_id": None,
                "error": str(_("Server error during claim. Please try again later.")),
            }

        return 200, {
            "total_claimed": total_claimed,
            "claimed": claimed_breakdown,
            "payout_order_id": order.pk,
            "error": None,
        }
