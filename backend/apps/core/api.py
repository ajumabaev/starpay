from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
import logging
import random

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.db.models import Sum
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from ninja import NinjaAPI, Router, Schema
from ninja.errors import ValidationError as NinjaValidationError
from pydantic import Field

from . import fragment_client
from .access import enforce_client_access
from .analytics import enqueue_analytics_events, maybe_snapshot_session_start
from .crypto import issue_sse_ticket, sse_signing_secret, verify_internal_token, verify_sse_ticket
from .ops_api import router as ops_router
from .exceptions import ClientError
from .jwt_auth import (
    REFRESH_COOKIE,
    clear_auth_cookies,
    create_access_token,
    create_refresh_token,
    decode_token,
    extract_access_token,
    set_auth_cookies,
)
from .limits import clamp_page_size
from .models import Asset, BuyOrder, TelegramGift, TreasuryLedgerEntry, WalletLedgerEntry
from .services import (
    apply_telegram_start_payload,
    build_quote,
    cancel_buy_order,
    create_buy_order,
    ensure_referral_code,
    fiat_amounts_for_gift_stars,
    fulfill_order,
    get_or_create_app_config,
    list_stars_packages,
    lookup_stars_recipient,
    mock_pay_order,
    nft_purchase_available,
    parse_volume_discount_tiers,
    stars_volume_tiers_for_config,
    serialize_order,
    serialize_quote_public,
    shop_premium_months,
    stars_bounds,
    stars_usdt_cost_linear,
    treasury_balance,
    validate_recipient_username,
    PRODUCT_NFT,
    apply_fiat_percent_discount,
    charge_usdt_for_product,
    charge_uzs_for_product,
    usdt_to_fiat,
)
from .sse import iter_user_event_stream
from .telegram_auth import verify_telegram_login_widget, verify_telegram_webapp_init_data
from .telegram_profile import (
    apply_telegram_profile as _sync_telegram_profile,
    apply_tg_user_snapshot,
    maybe_sync_user_from_init_data as _maybe_sync_user_from_init_data,
    normalize_telegram_username as _normalize_telegram_username,
    snapshot_from_tg_user,
)

User = get_user_model()
api = NinjaAPI(title="StarPay API", csrf=False)
router = Router()
logger = logging.getLogger(__name__)


class TGAuthIn(Schema):
    referral_code: str | None = None
    timezone: str | None = None


class ProfileUpdateIn(Schema):
    locale: str | None = None
    preferred_currency: str | None = None
    timezone: str | None = None
    theme_mode: str | None = None
    privacy_transparent: bool | None = None
    privacy_show_channel: bool | None = None
    privacy_show_leaderboard: bool | None = None
    privacy_show_purchases_stars: bool | None = None
    privacy_show_purchases_premium: bool | None = None
    privacy_show_purchases_gifts: bool | None = None
    privacy_show_purchases_nft: bool | None = None


class OnboardingSyncIn(Schema):
    """Merge onboarding progress — frontend decides what was shown."""

    pages: list[str] = Field(default_factory=list)
    elements: list[str] = Field(default_factory=list)


class PrizeWeekWinAckIn(Schema):
    week_key: str


class QuoteIn(Schema):
    asset: str = "STARS"
    fiat_currency: str = "UZS"
    quantity: int | None = None
    amount_crypto: str | None = None
    amount_fiat: str | None = None
    gift_id: str | None = None
    nft_slug: str | None = None


class CreateOrderIn(Schema):
    asset: str = "STARS"
    fiat_currency: str = "UZS"
    recipient: str = ""
    idempotency_key: str
    quantity: int | None = None
    amount_crypto: str | None = None
    amount_fiat: str | None = None
    gift_id: str | None = None
    gift_anonymous: bool = False
    gift_message: str = ""
    nft_slug: str | None = None


class NftPriceIn(Schema):
    price_stars: int


class NftWithdrawIn(Schema):
    recipient: str = ""


class ValidateRecipientIn(Schema):
    username: str
    asset: str = "STARS"
    months: int | None = None
    gift_id: str | None = None


class WarmGiftRecipientIn(Schema):
    gift_id: str | None = None
    gift_kind: str = "unlimited"


class PwaInstallIn(Schema):
    source: str = ""
    platform: str = ""


class ClientChannelIn(Schema):
    channel: str = ""


class MockPayIn(Schema):
    idempotency_key: str = ""


class CheckoutIn(Schema):
    method: str


class AnalyticsIn(Schema):
    events: list[dict[str, Any]] = Field(default_factory=list)


class RewardWithdrawIn(Schema):
    amount: str
    destination_address: str
    idempotency_key: str = ""


class RewardClaimIn(Schema):
    ids: list[int] = Field(default_factory=list)


class PromoCodeRedeemIn(Schema):
    code: str


class SpendGiftClaimIn(Schema):
    tier_id: str
    recipient: str
    anonymous: bool = False
    message: str = ""


class BalanceTopupIn(Schema):
    quantity: int
    idempotency_key: str


class SubscriptionOrderIn(Schema):
    plan_code: str
    idempotency_key: str


class BotIdentityIn(Schema):
    username: str


class BotUserTouchIn(Schema):
    telegram_id: int
    first_name: str | None = None
    last_name: str | None = None
    telegram_username: str | None = None
    language_code: str | None = None
    timezone: str | None = None
    referral_code: str | None = None


def _no_store_json(payload: dict, *, status: int = 200) -> JsonResponse:
    response = JsonResponse(payload, status=status)
    response["Cache-Control"] = "no-store, no-cache, private"
    response["Pragma"] = "no-cache"
    return response


def _require_internal(request) -> None:
    token = request.headers.get("X-Internal-Token", "")
    expected = getattr(settings, "INTERNAL_SERVICE_TOKEN", "") or ""
    if not verify_internal_token(token, expected):
        raise ClientError("FORBIDDEN", "Forbidden", 403)


def _user_from_access_token(request):
    """Valid access cookie → user. Missing or dead session → None (guest)."""
    token = extract_access_token(request)
    if not token:
        return None
    try:
        payload = decode_token(token, expected_type="access")
    except ValueError:
        return None
    user = User.objects.filter(id=payload.get("user_id")).first()
    if not user:
        return None
    request.starpay_user = user
    return user


def _require_user(request, *, mutation: bool = False):
    user = _user_from_access_token(request)
    if not user:
        raise ClientError("AUTH_REQUIRED", "Authentication required", 401)
    enforce_client_access(user=user, path=request.path, method=request.method)
    if mutation and request.method.upper() not in {"POST", "PUT", "PATCH", "DELETE"}:
        raise ClientError("METHOD_NOT_ALLOWED", "Method not allowed", 405)
    return user


def _optional_user(request):
    """Public catalog reads: anonymous OK; live session still gets member pricing."""
    user = _user_from_access_token(request)
    if user:
        enforce_client_access(user=user, path=request.path, method=request.method)
    return user


def _client_fingerprint(request, *, user=None, kind: str = "", extra: dict | None = None) -> dict:
    from .risk.fingerprint import capture_from_request

    return capture_from_request(request, user=user, kind=kind, extra=extra)


def _user_payload(user) -> dict:
    """Only fields the Mini App reads (auth, locale, timezone, currency, username)."""
    from .privacy import user_privacy_payload
    from .rewards import get_or_create_reward_balance

    link = ensure_referral_code(user)
    bal = get_or_create_reward_balance(user)
    if getattr(user, "telegram_id", None):
        from .user_profile_photo import nudge_profile_photo_sync

        nudge_profile_photo_sync(user)
    from .inventory_tracking import user_inventory_premium_unlocked
    from .pwa_install import is_pwa_recently_active

    return {
        "id": user.id,
        "telegram_id": user.telegram_id,
        "telegram_username": user.telegram_username or "",
        "telegram_first_name": user.telegram_first_name or "",
        "telegram_last_name": user.telegram_last_name or "",
        "locale": user.locale,
        "timezone": user.timezone,
        "preferred_currency": user.preferred_currency,
        "theme_mode": user.theme_mode,
        **user_privacy_payload(),
        "onboarding_pages_visited": list(user.onboarding_pages_visited or []),
        "onboarding_elements_seen": list(user.onboarding_elements_seen or []),
        "referral_code": link.code,
        "reward_stars": str(bal.available),
        "avatar_url": _user_avatar_url(user),
        "avatar_thumb_url": _user_avatar_thumb_url(user),
        "inventory_premium_unlocked": user_inventory_premium_unlocked(user),
        "pwa_installed": is_pwa_recently_active(user),
    }


def _user_avatar_url(user) -> str | None:
    from .user_profile_photo import user_avatar_api_path

    return user_avatar_api_path(user)


def _user_avatar_thumb_url(user) -> str | None:
    from .user_profile_photo import user_avatar_thumb_public_url

    return user_avatar_thumb_public_url(user)


def _normalize_locale(language_code: str | None) -> str:
    raw = (language_code or "").strip().lower().replace("_", "-")
    primary = raw.split("-", 1)[0] if raw else "en"
    return primary if primary in {"en", "ru", "uz"} else "en"


def _detect_currency(*, timezone_name: str | None) -> str:
    from .currency_detect import detect_preferred_currency

    return detect_preferred_currency(timezone_name=timezone_name)


def _parse_decimal(value: str | None, field: str) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ClientError("INVALID_AMOUNT", f"Invalid {field}", 400) from exc
    if amount <= 0:
        raise ClientError("INVALID_AMOUNT", f"Invalid {field}", 400)
    return amount


@router.get("/health/")
def health(request):
    """Liveness for Docker/Caddy: process + DB + Redis only (never wallet/celery).

    Full buy-path readiness lives on ``/ready/`` and is folded into public config
    so the frontend can show maintenance without Caddy draining the upstream.
    """
    from django.http import JsonResponse

    from .readiness import evaluate_infra

    report = evaluate_infra()
    alive = bool(report.get("ready"))
    payload = {
        "status": "ok" if alive else "unhealthy",
        "service": "StarPay",
        "ready": alive,
        "checks": report.get("checks") or {},
    }
    if not alive:
        return JsonResponse(payload, status=503)
    return payload


@router.get("/ready/")
def ready(request):
    """Full critical readiness (fragment, celery, env, card, …)."""
    from django.http import JsonResponse

    from .readiness import evaluate_readiness

    report = evaluate_readiness()
    payload = {
        "status": "ok" if report["ready"] else "unhealthy",
        "service": "StarPay",
        **report,
    }
    if not report["ready"]:
        return JsonResponse(payload, status=503)
    return payload


def _issue_telegram_login(
    request,
    tg_user: dict[str, Any],
    payload: TGAuthIn,
    *,
    locale_hint: str | None = None,
):
    telegram_id = int(tg_user["id"])
    locale = _normalize_locale(locale_hint or tg_user.get("language_code"))
    snap = snapshot_from_tg_user(tg_user)
    timezone_name = (payload.timezone or "").strip()[:64]
    preferred_currency = _detect_currency(timezone_name=timezone_name)
    user, created = User.objects.get_or_create(
        telegram_id=telegram_id,
        defaults={
            "username": f"tg_{telegram_id}",
            "telegram_first_name": snap["first_name"],
            "telegram_last_name": snap["last_name"],
            "telegram_username": snap["telegram_username"],
            "locale": locale,
            "timezone": timezone_name or "UTC",
            "preferred_currency": preferred_currency,
        },
    )
    if user.is_blocked:
        request.starpay_user = user
        raise ClientError("USER_BLOCKED", "User is blocked", 403)

    if created:
        from .event_bus import schedule_ops_customer_changed

        schedule_ops_customer_changed(user.id)

    updated = apply_tg_user_snapshot(user, tg_user, timezone_name=timezone_name)
    if updated:
        user.save(update_fields=updated)

    apply_telegram_start_payload(
        user,
        (payload.referral_code or "").strip(),
        is_new_user=created,
    )
    ensure_referral_code(user)
    from django.utils import timezone as dj_timezone

    now = dj_timezone.now()
    from .prize_leaderboard_miniapp_toast import stash_prize_win_toast_before_session_touch

    stash_prize_win_toast_before_session_touch(user)
    user.last_login = now
    user.last_miniapp_at = now
    user.save(update_fields=["last_login", "last_miniapp_at"])
    from .user_profile_photo import maybe_refresh_profile_photo_from_fragment

    maybe_refresh_profile_photo_from_fragment(user)
    from .risk.engine import get_or_create_risk_profile
    from .risk.fingerprint import KIND_LOGIN, persist_action_snapshot

    fp = _client_fingerprint(request, user=user, kind=KIND_LOGIN)
    persist_action_snapshot(user=user, kind=KIND_LOGIN, snapshot=fp)
    try:
        profile = get_or_create_risk_profile(user)
        profile.last_review_at = now
        profile.save(update_fields=["last_review_at", "updated_at"])
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("login_risk_profile_touch_failed")
    access = create_access_token(user_id=user.id, telegram_id=user.telegram_id)
    refresh = create_refresh_token(user_id=user.id)
    response = JsonResponse({"client_message": "Authentication successful", "user": _user_payload(user)})
    set_auth_cookies(response, access=access, refresh=refresh)
    return response


@router.post("/auth/telegram")
def auth_telegram(request, payload: TGAuthIn):
    enforce_client_access(user=None, path=request.path, method=request.method)
    init_data = (request.headers.get("X-Telegram-Init-Data") or "").strip()
    tg_user = verify_telegram_webapp_init_data(init_data)
    return _issue_telegram_login(request, tg_user, payload)


@router.post("/auth/telegram/widget")
def auth_telegram_widget(request, payload: TGAuthIn):
    """Telegram Login Widget (browser) — same session cookies as Mini App."""
    enforce_client_access(user=None, path=request.path, method=request.method)
    init_data = (request.headers.get("X-Telegram-Init-Data") or "").strip()
    tg_user = verify_telegram_login_widget(init_data)
    accept_lang = (request.headers.get("Accept-Language") or "").split(",")[0].strip()
    locale_hint = accept_lang[:2] if accept_lang else None
    return _issue_telegram_login(request, tg_user, payload, locale_hint=locale_hint)


@router.post("/auth/refresh")
def auth_refresh(request):
    raw = request.COOKIES.get(REFRESH_COOKIE)
    if not raw:
        raise ClientError("AUTH_REQUIRED", "Authentication required", 401)
    try:
        payload = decode_token(raw, expected_type="refresh")
    except ValueError as exc:
        raise ClientError("AUTH_REQUIRED", "Authentication required", 401) from exc
    user = User.objects.filter(id=payload.get("user_id")).first()
    if not user:
        raise ClientError("AUTH_REQUIRED", "Authentication required", 401)
    if user.is_blocked:
        request.starpay_user = user
        raise ClientError("USER_BLOCKED", "User is blocked", 403)
    from django.utils import timezone as dj_timezone

    now = dj_timezone.now()
    from .prize_leaderboard_miniapp_toast import stash_prize_win_toast_before_session_touch

    stash_prize_win_toast_before_session_touch(user)
    user.last_login = now
    user.last_miniapp_at = now
    user.save(update_fields=["last_login", "last_miniapp_at"])
    from .user_profile_photo import maybe_refresh_profile_photo_from_fragment

    maybe_refresh_profile_photo_from_fragment(user)
    access = create_access_token(user_id=user.id, telegram_id=user.telegram_id)
    refresh = create_refresh_token(user_id=user.id)
    response = JsonResponse({"client_message": "Session refreshed", "user": _user_payload(user)})
    set_auth_cookies(response, access=access, refresh=refresh)
    return response


def _logout_user_id(request) -> int | None:
    """Best-effort user id from access or refresh cookie. Expired cookies → None."""
    user = _user_from_access_token(request)
    if user is not None:
        return int(user.id)
    raw = request.COOKIES.get(REFRESH_COOKIE)
    if not raw:
        return None
    try:
        payload = decode_token(raw, expected_type="refresh")
    except ValueError:
        return None
    try:
        uid = int(payload.get("user_id") or 0)
    except (TypeError, ValueError):
        return None
    if uid <= 0:
        return None
    if not User.objects.filter(id=uid).exists():
        return None
    return uid


@router.post("/auth/logout")
def auth_logout(request):
    uid = None
    try:
        uid = _logout_user_id(request)
    except Exception:
        logger.exception("logout_user_resolve_failed")
        uid = None
    if uid:
        from .presence import mark_offline

        mark_offline(uid)
    response = JsonResponse({"client_message": "Logged out"})
    clear_auth_cookies(response)
    return response


@router.post("/auth/dev")
def auth_dev(request, payload: TGAuthIn):
    """Development-only browser session (no Telegram bot / widget)."""
    from .dev_browser_auth import dev_browser_auth_enabled, dev_browser_tg_user

    if not dev_browser_auth_enabled():
        raise ClientError("NOT_FOUND", "Not found", 404)
    enforce_client_access(user=None, path=request.path, method=request.method)
    return _issue_telegram_login(
        request,
        dev_browser_tg_user(),
        payload,
        locale_hint="ru",
    )


@router.get("/internal/bot-config")
def internal_bot_config(request):
    _require_internal(request)
    cfg = get_or_create_app_config()
    return _no_store_json(
        {
            "bot_enabled": cfg.bot_enabled,
            "bot_token": cfg.bot_token,
            "bot_username": cfg.bot_username,
            "webapp_url": settings.WEBAPP_ENTRY_URL,
            "support_url": (cfg.support_url or "").strip(),
            "config_version": cfg.config_version,
            "runnable": cfg.is_runnable(),
        }
    )


@router.post("/internal/bot-identity")
def internal_bot_identity(request, payload: BotIdentityIn):
    _require_internal(request)
    cfg = get_or_create_app_config()
    username = (payload.username or "").lstrip("@").strip()
    if username and cfg.bot_username != username:
        cfg.bot_username = username
        cfg.save(update_fields=["bot_username", "updated_at"])
    return {"client_message": "Bot identity saved", "bot_username": cfg.bot_username}


@router.post("/internal/bot-user-touch")
def internal_bot_user_touch(request, payload: BotUserTouchIn):
    _require_internal(request)
    telegram_id = int(payload.telegram_id)
    locale = _normalize_locale(payload.language_code)
    timezone_name = (payload.timezone or "").strip()[:64]
    preferred_currency = _detect_currency(timezone_name=timezone_name)
    # Bot always has a live Telegram User — missing username means cleared.
    first_name = (payload.first_name or "")[:150]
    last_name = (payload.last_name or "")[:150]
    telegram_username = _normalize_telegram_username(payload.telegram_username)

    user, created = User.objects.get_or_create(
        telegram_id=telegram_id,
        defaults={
            "username": f"tg_{telegram_id}",
            "telegram_first_name": first_name,
            "telegram_last_name": last_name,
            "telegram_username": telegram_username,
            "locale": locale,
            "timezone": timezone_name or "UTC",
            "preferred_currency": preferred_currency,
        },
    )
    updated = _sync_telegram_profile(
        user,
        first_name=first_name,
        last_name=last_name,
        telegram_username=telegram_username,
        # Only fill locale when unset (new rows already get it via defaults).
        locale=None if (user.locale or "").strip() else locale,
        timezone_name=timezone_name,
    )
    from django.utils import timezone as dj_timezone

    now = dj_timezone.now()
    touch_fields = ["last_bot_interaction_at"]
    user.last_bot_interaction_at = now
    unblocked = False
    if user.bot_blocked:
        user.bot_blocked = False
        user.bot_blocked_at = None
        touch_fields.extend(["bot_blocked", "bot_blocked_at"])
        unblocked = True
    if updated:
        touch_fields = list(dict.fromkeys([*updated, *touch_fields]))
    user.save(update_fields=touch_fields)
    if created or updated or unblocked:
        from .event_bus import schedule_ops_customer_changed

        schedule_ops_customer_changed(user.id)

    start_result = apply_telegram_start_payload(
        user,
        (payload.referral_code or "").strip(),
        is_new_user=created,
    )
    ensure_referral_code(user)

    from .ops_alerts import bind_ops_alert_recipient

    bind_ops_alert_recipient(
        telegram_id=telegram_id,
        telegram_username=user.telegram_username or telegram_username,
    )

    return _no_store_json(
        {
            "created": created,
            "locale": user.locale,
            "timezone": user.timezone,
            "telegram_first_name": user.telegram_first_name,
            "telegram_last_name": user.telegram_last_name,
            "telegram_username": user.telegram_username,
            "is_blocked": bool(user.is_blocked),
            "acquisition_source": (user.acquisition_source or "")
            or start_result.get("acquisition_source")
            or "",
        }
    )


@router.get("/public/shop-announcements")
def public_shop_announcements(
    request,
    locale: str = "",
    appearance: str = "",
    page: int = 1,
    page_size: int = 6,
):
    from .shop_announcements import (
        SHOP_ANNOUNCEMENTS_DEFAULT_PAGE_SIZE,
        cached_shop_announcement_api_items,
        normalize_shop_announcement_appearance,
        normalize_shop_announcement_locale,
        paginate_shop_announcement_items,
    )

    accept_lang = (request.headers.get("Accept-Language") or "").split(",")[0].strip()
    loc = normalize_shop_announcement_locale((locale or "").strip() or accept_lang)
    app = normalize_shop_announcement_appearance((appearance or "").strip() or "light")
    items = cached_shop_announcement_api_items(loc, appearance=app)
    payload = paginate_shop_announcement_items(
        items,
        page=page,
        page_size=page_size or SHOP_ANNOUNCEMENTS_DEFAULT_PAGE_SIZE,
    )
    response = JsonResponse(payload)
    response["Cache-Control"] = "public, max-age=60, stale-while-revalidate=120"
    response["Vary"] = "Accept-Language"
    return response


@router.get("/public/config")
def public_config(request):
    from .fx import get_usd_rub_rate, get_usd_uzs_rate
    from .payment_methods import list_payment_methods
    from .readiness import evaluate_client_gate

    cfg = get_or_create_app_config()
    report = evaluate_client_gate()
    system_ready = bool(report.get("ready"))
    # Frontend treats this as the single maintenance switch (admin OR not ready).
    maintenance = bool(cfg.maintenance_mode) or (not system_ready)
    usd_uzs = get_usd_uzs_rate(cfg.usd_uzs_rate)
    usd_rub = get_usd_rub_rate(cfg.usd_rub_rate)
    from .nft_inventory import (
        effective_nft_list_price_bounds,
        effective_nft_withdraw_fee_stars,
    )

    nft_list_min, nft_list_max = effective_nft_list_price_bounds(cfg)
    return {
        "maintenance_mode": maintenance,
        "ready": system_ready,
        "config_version": int(getattr(cfg, "config_version", 0) or 0),
        "support_url": cfg.support_url or None,
        "community_url": cfg.community_url or None,
        "bot_username": cfg.bot_username or None,
        "referral_enabled": bool(cfg.referral_enabled),
        "prize_leaderboard_enabled": bool(getattr(cfg, "prize_leaderboard_enabled", False)),
        "referral_prize_leaderboard_enabled": bool(
            getattr(cfg, "referral_prize_leaderboard_enabled", False)
        ),
        "spend_gifts_enabled": bool(getattr(cfg, "spend_gifts_enabled", False)),
        "giveaway_tickets_enabled": bool(getattr(cfg, "giveaway_tickets_enabled", True)),
        "giveaway_ticket_spend_uzs": str(
            getattr(cfg, "giveaway_ticket_spend_uzs", None) or "5000.00"
        ),
        "reward_withdraw_enabled": bool(cfg.reward_withdraw_enabled),
        "nft_inventory_enabled": bool(getattr(cfg, "nft_inventory_enabled", False)),
        "nft_list_min_stars": nft_list_min,
        "nft_list_max_stars": nft_list_max,
        "nft_withdraw_fee_stars": effective_nft_withdraw_fee_stars(cfg),
        "nft_sale_fee_percent": str(getattr(cfg, "nft_sale_fee_percent", 1) or 0),
        "nft_sale_fee_min_stars": int(getattr(cfg, "nft_sale_fee_min_stars", 1) or 0),
        "usd_uzs_rate": str(usd_uzs),
        "usd_rub_rate": str(usd_rub),
        "payment_methods": list_payment_methods(),
        "stars_volume_discounts": [
            {"min_qty": min_qty, "percent": str(percent)}
            for min_qty, percent in stars_volume_tiers_for_config(cfg)
        ],
        "premium_volume_discounts": [
            {"min_qty": min_qty, "percent": str(percent)}
            for min_qty, percent in parse_volume_discount_tiers(getattr(cfg, "premium_volume_discounts", None))
        ],
        "premium_months": shop_premium_months(cfg),
    }


_LANDING_STAR_QUANTITIES = (500, 1000, 2500, 5000)
_LANDING_STARS_CARD_COUNT = 4


@router.get("/public/stars-pricing")
def public_stars_pricing(request):
    """Guest-safe Stars package rows for the marketing landing (matches /orders/quote UZS)."""
    cfg = get_or_create_app_config()
    packages = list_stars_packages()
    package_qtys = [int(p["quantity"]) for p in packages]
    eligible = sorted({q for q in package_qtys if q > 0})
    if len(eligible) <= _LANDING_STARS_CARD_COUNT:
        quantities = eligible
    elif eligible:
        quantities = sorted(random.sample(eligible, k=_LANDING_STARS_CARD_COUNT))
    else:
        quantities = list(_LANDING_STAR_QUANTITIES)

    items: list[dict[str, Any]] = []
    uzs_per_star: Decimal | None = None
    for qty in quantities:
        try:
            quote = build_quote(
                asset_symbol="STARS",
                fiat_currency="UZS",
                quantity=int(qty),
                user=None,
            )
            pub = serialize_quote_public(quote)
        except ClientError:
            continue
        items.append(_landing_quote_row(pub, qty))
        if uzs_per_star is None:
            before = Decimal(str(pub.get("amount_fiat_before_discount") or pub["amount_fiat"]))
            if before > 0 and qty > 0:
                uzs_per_star = (before / Decimal(qty)).quantize(Decimal("0.01"))

    out: dict[str, Any] = {
        "items": items,
        "volume_discounts": [
            {"min_qty": min_qty, "percent": str(percent)}
            for min_qty, percent in stars_volume_tiers_for_config(cfg)
        ],
    }
    if uzs_per_star is not None and uzs_per_star > 0:
        out["uzs_per_star"] = str(uzs_per_star)
    lo, hi = stars_bounds()
    out["min_quantity"] = lo
    out["max_quantity"] = hi
    return out


_LANDING_PREMIUM_MONTHS = (12, 6, 3, 1)


def _landing_quote_row(pub: dict[str, Any], qty: int) -> dict[str, Any]:
    row: dict[str, Any] = {
        "quantity": int(qty),
        "amount_fiat": pub["amount_fiat"],
    }
    if pub.get("amount_fiat_before_discount") is not None:
        row["amount_fiat_before_discount"] = pub["amount_fiat_before_discount"]
    vol_raw = pub.get("volume_discount_percent")
    if vol_raw is not None and str(vol_raw).strip() != "":
        row["volume_discount_percent"] = str(vol_raw)
    return row


@router.get("/public/premium-pricing")
def public_premium_pricing(request):
    """Guest-safe Premium month plans for the marketing landing."""
    cfg = get_or_create_app_config()
    items: list[dict[str, Any]] = []
    for months in _LANDING_PREMIUM_MONTHS:
        try:
            quote = build_quote(
                asset_symbol="PREMIUM",
                fiat_currency="UZS",
                quantity=int(months),
                user=None,
            )
            pub = serialize_quote_public(quote)
        except ClientError:
            continue
        items.append(_landing_quote_row(pub, months))

    return {
        "items": items,
        "volume_discounts": [
            {"min_qty": min_qty, "percent": str(percent)}
            for min_qty, percent in parse_volume_discount_tiers(getattr(cfg, "premium_volume_discounts", None))
        ],
    }


_LANDING_GIFTS_COUNT = 5


@router.get("/public/gifts-pricing")
def public_gifts_pricing(request, locale: str = "en"):
    """Guest-safe random gift sample for the marketing landing (title, media, UZS)."""
    qs = (
        TelegramGift.objects.filter(is_available=True, telegram_present=True)
        .select_related(
            "media_revision",
            "media_revision__preview",
            "media_revision__thumb",
            "media_revision__animated",
        )
        .order_by("sort_order", "star_count", "gift_id")
    )
    eligible = [g for g in qs if g.titles_complete()]
    if not eligible:
        return {"items": []}
    pick = random.sample(eligible, k=min(_LANDING_GIFTS_COUNT, len(eligible)))
    items = [_serialize_gift(g, locale=locale) for g in pick]
    _attach_gift_prices(items, pick, user=None)
    return {"items": items}


@router.get("/public/stars-quote")
def public_stars_quote(request, quantity: int):
    """Single-qty Stars UZS row for the landing calculator (guest-safe)."""
    cfg = get_or_create_app_config()
    lo, hi = stars_bounds()
    qty = int(quantity or 0)
    if qty < lo or qty > hi:
        raise ClientError(
            "INVALID_AMOUNT",
            f"Stars amount must be between {lo} and {hi}",
            400,
        )
    quote = build_quote(
        asset_symbol="STARS",
        fiat_currency="UZS",
        quantity=qty,
        user=None,
    )
    pub = serialize_quote_public(quote)
    row: dict[str, Any] = {
        "quantity": qty,
        "amount_fiat": pub["amount_fiat"],
        "volume_discounts": [
            {"min_qty": min_qty, "percent": str(percent)}
            for min_qty, percent in stars_volume_tiers_for_config(cfg)
        ],
    }
    if pub.get("amount_fiat_before_discount") is not None:
        row["amount_fiat_before_discount"] = pub["amount_fiat_before_discount"]
    vol_raw = pub.get("volume_discount_percent")
    if vol_raw is not None and str(vol_raw).strip() != "":
        row["volume_discount_percent"] = str(vol_raw)
    return row


@router.get("/public/channel-photo")
def public_channel_photo(request):
    """Stream community channel avatar (Bot API file) without exposing the bot token."""
    from .telegram_channel import channel_photo_bytes

    cfg = get_or_create_app_config()
    payload = channel_photo_bytes(cfg=cfg)
    if not payload:
        raise ClientError("NOT_FOUND", "Channel photo not available", 404)
    body, content_type = payload
    response = HttpResponse(body, content_type=content_type)
    response["Cache-Control"] = "public, max-age=21600"
    return response


@router.get("/users/{user_id}/avatar")
def user_avatar(request, user_id: int):
    """Stored Telegram profile photo for app users (leaderboard / profile)."""
    import logging

    from .models import User
    from .user_profile_photo import user_profile_photo_bytes

    logger = logging.getLogger(__name__)
    user = User.objects.filter(pk=int(user_id)).first()
    if not user:
        raise ClientError("NOT_FOUND", "Photo not available", 404)
    try:
        payload = user_profile_photo_bytes(user, allow_fetch=True)
    except Exception:  # noqa: BLE001
        logger.exception("user_avatar_serve_failed user_id=%s", user_id)
        raise ClientError("NOT_FOUND", "Photo not available", 404)
    if not payload:
        raise ClientError("NOT_FOUND", "Photo not available", 404)
    body, content_type = payload
    response = HttpResponse(body, content_type=content_type)
    response["Cache-Control"] = "public, max-age=86400"
    return response


@router.get("/users/{user_id}/avatar/thumb")
def user_avatar_thumb(request, user_id: int):
    """128px WebP for leaderboard / list rows."""
    import logging

    from .models import User
    from .user_profile_photo import user_profile_photo_thumb_bytes

    logger = logging.getLogger(__name__)
    user = User.objects.filter(pk=int(user_id)).first()
    if not user:
        raise ClientError("NOT_FOUND", "Photo not available", 404)
    try:
        payload = user_profile_photo_thumb_bytes(user, allow_fetch=True)
    except Exception:  # noqa: BLE001
        logger.exception("user_avatar_thumb_serve_failed user_id=%s", user_id)
        raise ClientError("NOT_FOUND", "Photo not available", 404)
    if not payload:
        raise ClientError("NOT_FOUND", "Photo not available", 404)
    body, content_type = payload
    response = HttpResponse(body, content_type=content_type)
    response["Cache-Control"] = "public, max-age=86400"
    return response


@router.get("/recipients/photo/{telegram_id}")
def recipients_photo(request, telegram_id: int):
    """Cached Telethon profile photo for gift/NFT recipient avatars (img-tag safe)."""
    from .telethon_gifts import recipient_profile_photo_bytes

    tid = int(telegram_id or 0)
    if tid <= 0:
        raise ClientError("NOT_FOUND", "Photo not available", 404)
    payload = recipient_profile_photo_bytes(tid)
    if not payload:
        raise ClientError("NOT_FOUND", "Photo not available", 404)
    body, content_type = payload
    response = HttpResponse(body, content_type=content_type)
    response["Cache-Control"] = "public, max-age=21600"
    return response


@router.get("/me")
def me(request):
    user = _require_user(request)
    _maybe_sync_user_from_init_data(request, user)
    from .user_profile_photo import maybe_refresh_profile_photo_from_fragment

    maybe_refresh_profile_photo_from_fragment(user)
    from .nft_inventory import claim_pending_nfts_for_user

    claim_pending_nfts_for_user(user)
    return _user_payload(user)


@router.get("/me/avatar")
def me_avatar(request):
    """Avatar URL for open web — stored CDN/API or Fragment/Telegram sync on demand."""
    from .user_profile_photo import ensure_user_avatar_photo_url, nudge_profile_photo_sync

    user = _require_user(request)
    url = ensure_user_avatar_photo_url(user)
    if url:
        return {"photo_url": url}
    nudge_profile_photo_sync(user)
    return {"photo_url": None}


@router.post("/me/profile-photo-flush")
def me_profile_photo_flush(request):
    """Schedule pending debounced userpic → R2 (Mini App background / user left)."""
    user = _require_user(request)
    from .user_profile_photo import schedule_expedited_profile_photo_flush

    scheduled = schedule_expedited_profile_photo_flush(user)
    return {"ok": True, "scheduled": scheduled}


@router.get("/me/channel-subscription")
def me_channel_subscription(request):
    """News-channel membership for the visit ActionSheet."""
    user = _require_user(request)
    from .telegram_channel import channel_subscription_status

    cfg = get_or_create_app_config()
    status = channel_subscription_status(cfg=cfg, telegram_id=user.telegram_id)
    if status is None:
        return {
            "subscribed": False,
            "checkable": False,
            "channel_url": "",
            "channel_title": "",
            "channel_photo_url": "",
        }
    return status


@router.post("/me/pwa-install")
def me_pwa_install(request, payload: PwaInstallIn):
    user = _require_user(request, mutation=True)
    from .pwa_install import record_pwa_install

    return record_pwa_install(user, source=payload.source, platform=payload.platform)


@router.post("/me/client-channel")
def me_client_channel(request, payload: ClientChannelIn):
    user = _require_user(request, mutation=True)
    from .pwa_install import record_client_channel

    return record_client_channel(user, channel=payload.channel)


@router.patch("/me")
def update_me(request, payload: ProfileUpdateIn):
    user = _require_user(request, mutation=True)
    updated: list[str] = []
    if payload.locale:
        loc = _normalize_locale(payload.locale)
        if loc != user.locale:
            user.locale = loc
            updated.append("locale")
    if payload.preferred_currency:
        cur = payload.preferred_currency.strip().upper()[:3]
        if cur in {"USD", "RUB", "UZS"} and cur != user.preferred_currency:
            user.preferred_currency = cur
            updated.append("preferred_currency")
    currency_from_client = bool((payload.preferred_currency or "").strip())
    if payload.timezone:
        tz = payload.timezone.strip()[:64]
        if tz and tz != user.timezone:
            if not currency_from_client:
                from .currency_detect import auto_currency_upgrade

                new_currency = auto_currency_upgrade(
                    previous_timezone=user.timezone,
                    previous_currency=user.preferred_currency,
                    new_timezone=tz,
                )
                if new_currency:
                    user.preferred_currency = new_currency
                    updated.append("preferred_currency")
            user.timezone = tz
            updated.append("timezone")
    if payload.theme_mode is not None:
        from .theme_mode import normalize_theme_mode

        mode = normalize_theme_mode(payload.theme_mode)
        if mode != user.theme_mode:
            user.theme_mode = mode
            updated.append("theme_mode")
    if updated:
        user.save(update_fields=updated)
    return _user_payload(user)


@router.patch("/me/onboarding")
def sync_onboarding(request, payload: OnboardingSyncIn):
    """Persist pages visited and elements seen (union merge)."""
    user = _require_user(request, mutation=True)
    pages = [str(p).strip() for p in (user.onboarding_pages_visited or []) if str(p).strip()]
    elements = [str(e).strip() for e in (user.onboarding_elements_seen or []) if str(e).strip()]
    changed = False
    for raw in payload.pages:
        key = (raw or "").strip()
        if key and key not in pages:
            pages.append(key)
            changed = True
    for raw in payload.elements:
        key = (raw or "").strip()
        if key and key not in elements:
            elements.append(key)
            changed = True
    if changed:
        user.onboarding_pages_visited = pages
        user.onboarding_elements_seen = elements
        user.save(update_fields=["onboarding_pages_visited", "onboarding_elements_seen"])
    return {"pages": pages, "elements": elements}


@router.get("/me/prize-week-win")
def me_prize_week_win(request):
    """Pending weekly-rating win toast after a closed week (Mini App return)."""
    user = _require_user(request)
    from .prize_leaderboard_miniapp_toast import get_pending_prize_win_toast

    payload = get_pending_prize_win_toast(user)
    if not payload:
        return {"pending": False}
    return {"pending": True, **payload}


@router.post("/me/prize-week-win/ack")
def me_prize_week_win_ack(request, payload: PrizeWeekWinAckIn):
    user = _require_user(request, mutation=True)
    from .prize_leaderboard_miniapp_toast import ack_prize_win_toast

    ok = ack_prize_win_toast(user=user, week_key=payload.week_key)
    return {"ok": ok}


@router.get("/assets")
def list_assets(request):
    _optional_user(request)
    rows = Asset.objects.filter(is_enabled=True).order_by("symbol")
    items = []
    for a in rows:
        lo, hi = stars_bounds(a) if a.symbol.upper() == "STARS" else (int(a.min_buy_amount), int(a.max_buy_amount))
        items.append(
            {
                "symbol": a.symbol,
                "name": a.name,
                "decimals": a.decimals,
                "icon_url": a.icon_url,
                "min_buy_amount": str(lo),
                "max_buy_amount": str(hi),
                "product_type": a.product_type,
            }
        )
    return {"items": items}


@router.get("/packages")
def list_packages(request):
    _optional_user(request)
    return {"items": list_stars_packages()}


def _media_url(asset) -> str:
    if not asset:
        return ""
    return (getattr(asset, "url", None) or "").strip()


def _serialize_gift(gift: TelegramGift, *, locale: str = "en") -> dict[str, Any]:
    from .gift_media_proxy import gift_public_media_urls

    media = gift_public_media_urls(gift)
    rev = gift.media_revision
    preview = media["preview_url"]
    thumb = media["thumb_url"]
    animated = media["animated_url"]
    if rev:
        preview = preview or _media_url(rev.preview) or _media_url(rev.thumb)
        thumb = thumb or _media_url(rev.thumb) or preview
        animated = animated or _media_url(rev.animated)
    return {
        "id": gift.gift_id,
        "gift_id": gift.gift_id,
        "star_count": int(gift.star_count),
        "is_animated": bool(gift.is_animated),
        "title": gift.resolve_title(locale),
        "title_en": gift.title_en,
        "title_ru": gift.title_ru,
        "title_uz": gift.title_uz,
        "media_revision_id": str(rev.id) if rev else "",
        "preview_url": preview,
        "thumb_url": thumb,
        "animated_url": animated,
    }



def _attach_gift_prices(
    items: list[dict[str, Any]],
    gifts: list[TelegramGift],
    *,
    user,
) -> None:
    """One Fragment sample → fiat for every gift on the page (no N+1 quotes)."""
    if not items or not gifts:
        return
    try:
        sample_cost = stars_usdt_cost_linear(fragment_client.STARS_MIN)
        unit = (sample_cost / Decimal(fragment_client.STARS_MIN)).quantize(
            Decimal("0.000001")
        )
        cfg = get_or_create_app_config()
    except Exception:
        return
    by_id = {g.gift_id: g for g in gifts}
    for payload in items:
        row = by_id.get(payload.get("gift_id") or "")
        if not row:
            continue
        try:
            priced = fiat_amounts_for_gift_stars(
                int(row.star_count),
                user=user,
                fiat_currency="UZS",
                unit_usdt=unit,
                config=cfg,
            )
        except Exception:
            continue
        payload.update(priced)


@router.get("/gifts")
def gifts_list(request, locale: str = "en", page: int = 1, page_size: int = 12):
    user = _optional_user(request)
    page = max(int(page or 1), 1)
    page_size = clamp_page_size(page_size or 12)
    page_size = min(page_size, 48)
    qs = (
        TelegramGift.objects.filter(is_available=True, telegram_present=True)
        .select_related(
            "media_revision",
            "media_revision__preview",
            "media_revision__thumb",
            "media_revision__animated",
        )
        .order_by("sort_order", "star_count", "gift_id")
    )
    # Titles gate is Python-side (admin completeness); paginate after filter.
    eligible = [g for g in qs if g.titles_complete()]
    total = len(eligible)
    start = (page - 1) * page_size
    end = start + page_size
    page_gifts = eligible[start:end]
    items = [_serialize_gift(g, locale=locale) for g in page_gifts]
    _attach_gift_prices(items, page_gifts, user=user)
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": items,
    }


@router.get("/gifts/{gift_id}")
def gifts_detail(request, gift_id: str, locale: str = "en"):
    user = _optional_user(request)
    gift = (
        TelegramGift.objects.filter(
            gift_id=str(gift_id).strip(),
            is_available=True,
            telegram_present=True,
        )
        .select_related(
            "media_revision",
            "media_revision__preview",
            "media_revision__thumb",
            "media_revision__animated",
        )
        .first()
    )
    if not gift or not gift.titles_complete():
        raise ClientError("GIFT_UNAVAILABLE", "This gift is not available", 404)
    payload = _serialize_gift(gift, locale=locale)
    _attach_gift_prices([payload], [gift], user=user)
    return payload


@router.get("/gifts/{gift_id}/preview")
def gifts_media_preview(request, gift_id: str):
    """Public Telegram-backed sticker preview (no Mini App auth — used by <img> / admin)."""
    from .gift_media_proxy import download_gift_media

    content, content_type = download_gift_media(str(gift_id).strip(), kind="preview")
    return _cached_media_response(
        request,
        content,
        content_type=content_type,
        cache_control="public, max-age=86400, stale-while-revalidate=604800",
    )


@router.get("/gifts/{gift_id}/thumb")
def gifts_media_thumb(request, gift_id: str):
    """Lightweight list thumb (Telegram Document thumb)."""
    from .gift_media_proxy import download_gift_media

    content, content_type = download_gift_media(str(gift_id).strip(), kind="thumb")
    return _cached_media_response(
        request,
        content,
        content_type=content_type,
        cache_control="public, max-age=86400, stale-while-revalidate=604800",
    )


@router.get("/gifts/{gift_id}/animated")
def gifts_media_animated(request, gift_id: str):
    """Public Telegram-backed animated sticker (TGS/WebM)."""
    from .gift_media_proxy import download_gift_media

    content, content_type = download_gift_media(str(gift_id).strip(), kind="animated")
    return _cached_media_response(
        request,
        content,
        content_type=content_type,
        cache_control="public, max-age=86400, stale-while-revalidate=604800",
    )


def _media_etag(content: bytes) -> str:
    import hashlib

    return '"' + hashlib.sha1(content).hexdigest() + '"'


def _cached_media_response(
    request,
    content: bytes,
    *,
    content_type: str,
    cache_control: str,
):
    etag = _media_etag(content)
    inm = (request.META.get("HTTP_IF_NONE_MATCH") or "").strip()
    if inm and etag in inm:
        resp = HttpResponse(status=304)
        resp["ETag"] = etag
        resp["Cache-Control"] = cache_control
        return resp
    resp = HttpResponse(content, content_type=content_type)
    resp["ETag"] = etag
    resp["Cache-Control"] = cache_control
    return resp


def _attach_nft_prices(payloads: list[dict[str, Any]], *, user=None) -> None:
    from .subscriptions import apply_subscription_discount, subscription_discount_for_user

    if not payloads:
        return
    cfg = get_or_create_app_config()
    sub_pct, _ = subscription_discount_for_user(user)
    # One Fragment sample (Redis-cached) for the whole page when not on fixed USD.
    unit_usdt: Decimal | None = None
    if not getattr(cfg, "buy_price_fixed_nft", False):
        try:
            sample = stars_usdt_cost_linear(fragment_client.STARS_MIN)
            unit_usdt = sample / Decimal(fragment_client.STARS_MIN)
        except ClientError:
            return
    for payload in payloads:
        stars = int(payload.get("stars_price") or 0)
        if stars <= 0:
            continue
        if unit_usdt is not None:
            usdt_cost = (unit_usdt * Decimal(stars)).quantize(
                Decimal("0.000001"), rounding=ROUND_HALF_UP
            )
        else:
            try:
                usdt_cost = stars_usdt_cost_linear(stars)
            except ClientError:
                usdt_cost = Decimal("0")
        try:
            usdt_full = charge_usdt_for_product(
                cfg,
                PRODUCT_NFT,
                usdt_cost=usdt_cost,
                quantity=stars,
            )
        except ClientError:
            continue
        usdt_charged = apply_subscription_discount(
            usdt_charged=usdt_full,
            usdt_cost_floor=usdt_cost if usdt_cost > 0 else usdt_full,
            discount_percent=sub_pct,
        )
        fixed_uzs = charge_uzs_for_product(cfg, PRODUCT_NFT, quantity=stars)
        if fixed_uzs is not None:
            fiat_before = fixed_uzs
            fiat_amount = apply_fiat_percent_discount(fixed_uzs, sub_pct)
        else:
            fiat_before = usdt_to_fiat(usdt_full, "UZS", cfg)
            fiat_amount = usdt_to_fiat(usdt_charged, "UZS", cfg)
        payload["amount_fiat"] = str(fiat_amount)
        payload["price_uzs"] = str(fiat_amount)
        payload["fiat_currency"] = "UZS"
        if sub_pct > 0:
            payload["amount_fiat_before_discount"] = str(fiat_before)
            payload["subscription_discount_percent"] = str(sub_pct)


def _mix_nft_rows_round_robin(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Interleave collections for browse (cheap-first within each group)."""
    from .nft_catalog import _mix_nft_rows_seeded

    return _mix_nft_rows_seeded(rows, seed=None)


def _mix_nft_rows_seeded(rows: list[dict[str, Any]], *, seed: int | None) -> list[dict[str, Any]]:
    from .nft_catalog import _mix_nft_rows_seeded as _impl

    return _impl(rows, seed=seed)


# Sticky per-user mix order so remount / pagination stays consistent for hours.
NFT_MIX_SESSION_TTL = 3 * 3600


def _stable_mix_nft_rows_for_user(
    rows: list[dict[str, Any]],
    *,
    user_id: int,
    context: str = "default",
) -> list[dict[str, Any]]:
    """Backward-compatible wrapper — prefer ``nft_catalog.sticky_listing_order``."""
    from .nft_catalog import NFT_MIX_SESSION_TTL as _ttl
    from .nft_catalog import sticky_listing_order

    global NFT_MIX_SESSION_TTL
    NFT_MIX_SESSION_TTL = _ttl
    return sticky_listing_order(rows, user_id=user_id, context=context, mode="mix")


def _load_live_nft_catalog() -> list[dict[str, Any]]:
    from .telethon_nft import fetch_live_resale_catalog, resolve_nft_gift_ids_for_catalog

    cfg = get_or_create_app_config()
    gift_ids = resolve_nft_gift_ids_for_catalog(cfg)
    if not gift_ids:
        return []
    # Browse is cache-only — Celery sync_collectible_nfts refreshes Redis.
    return fetch_live_resale_catalog(gift_ids, use_cache=True, allow_refresh=False)


def _inventory_row_payload(row, *, user):
    from .nft_inventory import user_nft_to_api_dict

    out = user_nft_to_api_dict(row, viewer=user)
    _attach_nft_prices([out], user=user)
    return out


def _serialize_user_gift(row, *, locale: str = "en") -> dict:
    gift = row.telegram_gift
    gift_payload = _serialize_gift(gift, locale=locale)
    meta = row.metadata if isinstance(row.metadata, dict) else {}
    withdraw = meta.get("withdraw") if isinstance(meta.get("withdraw"), dict) else {}
    return {
        "id": str(row.id),
        "gift_id": gift.gift_id,
        "title": gift_payload.get("title") or "",
        "star_count": int(gift.star_count or 0),
        "source": row.source,
        "status": row.status,
        "is_animated": bool(gift.is_animated),
        "thumb_url": gift_payload.get("thumb_url"),
        "preview_url": gift_payload.get("preview_url"),
        "animated_url": gift_payload.get("animated_url"),
        "gift": gift_payload,
        "recipient": (withdraw.get("recipient") or "") if withdraw else "",
        "anonymous": bool(withdraw.get("anonymous")) if withdraw else False,
        "message": (withdraw.get("message") or "") if withdraw else "",
        "completed_at": withdraw.get("completed_at") if withdraw else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


class InventoryGiftWithdrawIn(Schema):
    recipient: str
    anonymous: bool = False
    message: str = ""


@router.get("/inventory/gifts")
def inventory_gifts_list(request, page: int = 1, page_size: int = 24):
    """Ordinary Telegram gifts in inventory (separate from NFT /inventory)."""
    user = _require_user(request)
    from .models import UserGift

    page = max(int(page or 1), 1)
    page_size = min(clamp_page_size(page_size or 24), 48)
    locale = (getattr(user, "locale", None) or "en").lower()[:2]
    qs = (
        UserGift.objects.filter(user=user, status=UserGift.STATUS_IN_INVENTORY)
        .select_related("telegram_gift", "telegram_gift__media_revision")
        .order_by("-created_at", "-id")
    )
    total = qs.count()
    start = (page - 1) * page_size
    rows = list(qs[start : start + page_size])
    items = [_serialize_user_gift(row, locale=locale) for row in rows]
    return {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "has_more": start + len(items) < total,
    }


@router.get("/inventory/gifts/{gift_row_id}")
def inventory_gift_detail(request, gift_row_id: str):
    user = _require_user(request)
    from .models import UserGift

    row = (
        UserGift.objects.filter(id=gift_row_id, user=user)
        .exclude(status=UserGift.STATUS_WITHDRAWN)
        .select_related("telegram_gift", "telegram_gift__media_revision")
        .first()
    )
    if not row:
        # Allow success page to read a just-withdrawn gift briefly.
        row = (
            UserGift.objects.filter(id=gift_row_id, user=user, status=UserGift.STATUS_WITHDRAWN)
            .select_related("telegram_gift", "telegram_gift__media_revision")
            .first()
        )
    if not row:
        raise ClientError("USER_GIFT_NOT_FOUND", "Gift not found", 404)
    locale = (getattr(user, "locale", None) or "en").lower()[:2]
    return _serialize_user_gift(row, locale=locale)


@router.post("/inventory/gifts/{gift_row_id}/withdraw")
def inventory_gift_withdraw(request, gift_row_id: str, payload: InventoryGiftWithdrawIn):
    user = _require_user(request)
    from .gift_send import start_user_gift_withdraw
    from .tasks import execute_user_gift_withdraw_task

    row = start_user_gift_withdraw(
        user=user,
        user_gift_id=gift_row_id,
        recipient=payload.recipient,
        anonymous=bool(payload.anonymous),
        message=payload.message or "",
    )
    execute_user_gift_withdraw_task.delay(str(row.id))
    locale = (getattr(user, "locale", None) or "en").lower()[:2]
    return _serialize_user_gift(row, locale=locale)


@router.get("/inventory")
def inventory_list(
    request,
    q: str = "",
    collection: str = "",
    model: str = "",
    backdrop: str = "",
    symbol: str = "",
    sort: str = "newest",
    page: int = 1,
    page_size: int = 12,
):
    user = _require_user(request)
    page = max(int(page or 1), 1)
    page_size = min(clamp_page_size(page_size or 12), 48)
    from .nft_inventory import (
        apply_user_nft_filters,
        assert_nft_inventory_enabled,
        facets_from_qs,
        inventory_qs_for_user,
    )

    assert_nft_inventory_enabled()
    base_qs = inventory_qs_for_user(user)
    facets = facets_from_qs(base_qs)
    qs = apply_user_nft_filters(
        base_qs,
        q=q,
        collection=collection,
        model=model,
        backdrop=backdrop,
        symbol=symbol,
    )
    sort_key = (sort or "newest").strip().lower()
    orderings = {
        "price_asc": ("list_price_stars", "id"),
        "price_desc": ("-list_price_stars", "-id"),
        "newest": ("-updated_at", "-id"),
        "oldest": ("updated_at", "id"),
        "num_asc": ("asset__num", "id"),
        "num_desc": ("-asset__num", "-id"),
    }
    qs = qs.order_by(*orderings.get(sort_key, ("-updated_at", "-id")))
    total = qs.count()
    start = (page - 1) * page_size
    items = [_inventory_row_payload(row, user=user) for row in qs[start : start + page_size]]
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": items,
        "collections": facets["collections"],
        "facets": facets,
        "expanding": False,
    }


@router.get("/inventory/facets")
def inventory_facets(request):
    user = _require_user(request)
    from .nft_inventory import assert_nft_inventory_enabled, facets_from_qs, inventory_qs_for_user

    assert_nft_inventory_enabled()
    return facets_from_qs(inventory_qs_for_user(user))


@router.get("/inventory/deposit-info")
def inventory_deposit_info(request):
    _require_user(request)
    from .nft_inventory import (
        assert_nft_inventory_enabled,
        custody_deposit_username,
        deposit_gift_guide_images,
    )

    assert_nft_inventory_enabled()
    username = custody_deposit_username()
    if not username:
        raise ClientError("NFT_CUSTODY_NOT_CONFIGURED", "NFT custody account is unavailable", 503)
    return {
        "username": username,
        "gift_guide_images": deposit_gift_guide_images(),
        "instructions": [
            f"Open @{username} in Telegram.",
            "Send the collectible gift to this account.",
            "Return to StarPay; the gift will appear in your inventory automatically.",
        ],
    }


@router.get("/inventory/premium/unlocked")
def inventory_premium_unlocked(request):
    """Whether the Premium inventory tab should be shown (any grant ever)."""
    user = _require_user(request)
    from .inventory_tracking import user_inventory_premium_unlocked

    return {"unlocked": user_inventory_premium_unlocked(user)}


@router.get("/inventory/premium")
def inventory_premium_list(request, page: int = 1, page_size: int = 24):
    """Telegram Premium months in inventory (prize grants)."""
    user = _require_user(request)
    from .inventory_tracking import serialize_premium_grant, user_inventory_premium_unlocked
    from .models import UserPremiumGrant

    page = max(int(page or 1), 1)
    page_size = min(clamp_page_size(page_size or 24), 48)
    qs = (
        UserPremiumGrant.objects.filter(
            user=user,
            status=UserPremiumGrant.STATUS_IN_INVENTORY,
        )
        .order_by("-created_at", "-id")
    )
    total = qs.count()
    start = (page - 1) * page_size
    rows = list(qs[start : start + page_size])
    items = [serialize_premium_grant(row) for row in rows]
    return {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "has_more": start + len(items) < total,
        "unlocked": user_inventory_premium_unlocked(user),
    }


class InventoryPremiumRedeemIn(Schema):
    premium_months: int
    quantity: int = 1
    recipient: str = ""


@router.post("/inventory/premium/redeem")
def inventory_premium_redeem(request, payload: InventoryPremiumRedeemIn):
    """Activate Premium months from inventory (Fragment) — queued async like gift withdraw."""
    user = _require_user(request)
    from .inventory_tracking import serialize_premium_grant
    from .premium_redeem import start_premium_redeem
    from .tasks import execute_user_premium_redeem_task

    grants = start_premium_redeem(
        user=user,
        premium_months=int(payload.premium_months or 0),
        recipient=payload.recipient or "",
        quantity=int(payload.quantity or 1),
    )
    for grant in grants:
        execute_user_premium_redeem_task.delay(str(grant.id))
    return {
        "ok": True,
        "quantity": len(grants),
        "items": [serialize_premium_grant(g) for g in grants],
    }


@router.get("/inventory/history")
def inventory_history(request, page: int = 1, page_size: int = 20):
    user = _require_user(request)
    from .inventory_tracking import merged_inventory_history
    from .nft_inventory import nft_inventory_enabled

    return merged_inventory_history(
        user,
        page=page,
        page_size=page_size,
        include_nft=nft_inventory_enabled(),
    )


@router.get("/inventory/{slug}")
def inventory_detail(request, slug: str):
    user = _require_user(request)
    from .nft_inventory import assert_nft_inventory_enabled, inventory_qs_for_user

    assert_nft_inventory_enabled()
    row = inventory_qs_for_user(user).filter(asset__slug=str(slug or "").strip()).first()
    if not row:
        raise ClientError("NFT_NOT_OWNED", "NFT not found in your inventory", 404)
    return _inventory_row_payload(row, user=user)


@router.post("/inventory/{slug}/list")
def inventory_list_nft(request, slug: str, payload: NftPriceIn):
    user = _require_user(request, mutation=True)
    from .nft_inventory import list_user_nft

    return _inventory_row_payload(
        list_user_nft(user, slug, price_stars=payload.price_stars),
        user=user,
    )


@router.post("/inventory/{slug}/unlist")
def inventory_unlist_nft(request, slug: str):
    user = _require_user(request, mutation=True)
    from .nft_inventory import unlist_user_nft

    return _inventory_row_payload(unlist_user_nft(user, slug), user=user)


@router.patch("/inventory/{slug}/price")
def inventory_update_price(request, slug: str, payload: NftPriceIn):
    user = _require_user(request, mutation=True)
    from .nft_inventory import update_list_price

    return _inventory_row_payload(
        update_list_price(user, slug, price_stars=payload.price_stars),
        user=user,
    )


@router.post("/inventory/{slug}/withdraw")
def inventory_withdraw_nft(request, slug: str, payload: NftWithdrawIn):
    user = _require_user(request, mutation=True)
    from .nft_inventory import withdraw_user_nft
    from .risk.fingerprint import KIND_NFT_WITHDRAW

    fp = _client_fingerprint(request, user=user, kind=KIND_NFT_WITHDRAW)
    row = withdraw_user_nft(
        user, slug, recipient=payload.recipient or "", client_fingerprint=fp
    )
    out = _inventory_row_payload(row, user=user)
    from .risk.gates import user_risk_review_payload

    review = user_risk_review_payload(user)
    if review.get("risk_review"):
        out["risk_review"] = True
        out["meta_safe"] = {"risk_review": True}
    return out


@router.get("/nfts")
def nfts_list(
    request,
    q: str = "",
    collection: str = "",
    model: str = "",
    backdrop: str = "",
    symbol: str = "",
    sort: str = "mix",
    page: int = 1,
    page_size: int = 12,
):
    """Browse Collectible Gift resales from PostgreSQL (Celery-synced)."""
    user = _optional_user(request)
    page = max(int(page or 1), 1)
    page_size = min(clamp_page_size(page_size or 12), 48)
    cfg = get_or_create_app_config()
    purchase_ok = nft_purchase_available(config=cfg)

    if getattr(cfg, "nft_inventory_enabled", False):
        from .nft_inventory import (
            apply_user_nft_filters,
            facets_from_qs,
            listed_user_nfts_qs,
            user_nft_to_api_dict,
        )

        base_qs = listed_user_nfts_qs()
        facets = facets_from_qs(base_qs)
        qs = apply_user_nft_filters(
            base_qs,
            q=q,
            collection=collection,
            model=model,
            backdrop=backdrop,
            symbol=symbol,
        )
        sort_key = (sort or "mix").strip().lower()
        orderings = {
            "price_asc": ("list_price_stars", "id"),
            "price_desc": ("-list_price_stars", "-id"),
            "newest": ("-listed_at", "-updated_at"),
            "oldest": ("listed_at", "updated_at"),
            "num_asc": ("asset__num", "id"),
            "num_desc": ("-asset__num", "-id"),
        }
        qs = qs.order_by(*orderings.get(sort_key, ("-listed_at", "-updated_at")))
        total = qs.count()
        start = (page - 1) * page_size
        items = [user_nft_to_api_dict(row, viewer=user) for row in qs[start : start + page_size]]
        _attach_nft_prices(items, user=user)
        return {
            "page": page,
            "page_size": page_size,
            "total": total,
            "items": items,
            "collections": facets["collections"],
            "facets": facets,
            "purchase_available": purchase_ok,
            "expanding": False,
        }

    from .nft_catalog import (
        active_listings_qs,
        apply_facet_filters,
        browse_context_key,
        db_search_prefilter,
        facets_payload,
        filter_listings_by_query,
        listing_to_api_dict,
        sort_listing_rows,
    )

    facets = facets_payload()
    empty = {
        "page": page,
        "page_size": page_size,
        "total": 0,
        "items": [],
        "collections": facets["collections"],
        "facets": facets,
        "purchase_available": purchase_ok,
        "expanding": False,
    }

    from .nft_catalog import is_nft_catalog_enabled

    if not is_nft_catalog_enabled(cfg):
        empty["purchase_available"] = False
        return empty

    def _csv_values(raw: str) -> list[str]:
        return [part.strip() for part in (raw or "").split(",") if part.strip()]

    query = (q or "").strip()
    coll_vals = _csv_values(collection)
    model_vals = _csv_values(model)
    backdrop_vals = _csv_values(backdrop)
    symbol_vals = _csv_values(symbol)
    sort_key = (sort or "mix").strip().lower() or "mix"
    ctx = browse_context_key(
        sort=sort_key,
        q=query,
        collections=coll_vals,
        models=model_vals,
        backdrops=backdrop_vals,
        symbols=symbol_vals,
    )

    qs = active_listings_qs()
    qs = apply_facet_filters(
        qs,
        collections=coll_vals,
        models=model_vals,
        backdrops=backdrop_vals,
        symbols=symbol_vals,
    )
    if query:
        qs = db_search_prefilter(qs, query)

    # Cap candidates for in-memory fuzzy + mix (catalog is Celery-bounded).
    candidates = list(qs[:2500])
    score_by_slug: dict[str, float] = {}
    if query:
        scored = filter_listings_by_query(candidates, query)
        candidates = [row for _, row in scored]
        score_by_slug = {row.slug: sc for sc, row in scored}

    candidates = sort_listing_rows(
        candidates,
        sort=sort_key,
        score_by_slug=score_by_slug if query else None,
        user_id=int(getattr(user, "id", 0) or 0),
        context=ctx,
    )

    total = len(candidates)
    start = (page - 1) * page_size
    page_rows = [listing_to_api_dict(r) for r in candidates[start : start + page_size]]
    for item in page_rows:
        item["purchase_available"] = purchase_ok
    _attach_nft_prices(page_rows, user=user)

    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": page_rows,
        "collections": facets["collections"],
        "facets": facets,
        "purchase_available": purchase_ok,
        "expanding": False,
    }


@router.get("/nfts/facets")
def nfts_facets(request):
    """Lightweight filter options — independent of catalog list cache/pagination."""
    _optional_user(request)
    cfg = get_or_create_app_config()
    if getattr(cfg, "nft_inventory_enabled", False):
        from .nft_inventory import facets_from_qs, listed_user_nfts_qs

        return facets_from_qs(listed_user_nfts_qs())
    from .nft_catalog import facets_payload, is_nft_catalog_enabled

    if not is_nft_catalog_enabled(cfg):
        return {
            "collections": [],
            "models": [],
            "backdrops": [],
            "symbols": [],
        }
    facets = facets_payload()
    return {
        "collections": facets["collections"],
        "models": facets["models"],
        "backdrops": facets["backdrops"],
        "symbols": facets["symbols"],
    }


@router.get("/nfts/{slug}/preview-image")
def nfts_preview_image(request, slug: str, size: str = "medium"):
    """Same-origin Fragment preview proxy (Telegram WebView + CORS-safe sampling)."""
    variant = "large" if str(size or "").lower() == "large" else "medium"
    return _proxy_fragment_nft_asset(request, slug, kind="preview", size=variant)


@router.get("/nfts/{slug}/lottie")
def nfts_lottie(request, slug: str):
    """Same-origin Fragment Lottie JSON proxy for NFT hero animation."""
    return _proxy_fragment_nft_asset(request, slug, kind="lottie", size="medium")


def _proxy_fragment_nft_asset(request, slug: str, *, kind: str, size: str = "medium"):
    import re

    import httpx
    from django.core.cache import cache

    from .telethon_nft import fragment_nft_animated_url, fragment_nft_preview_url

    key = str(slug or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,120}", key):
        raise ClientError("NFT_UNAVAILABLE", "Invalid NFT slug", 404)

    size_key = "large" if str(size or "").lower() == "large" else "medium"

    if kind == "lottie":
        urls = [fragment_nft_animated_url(key)]
        cache_key = f"nft_frag_lottie_v2:{key}"
        default_type = "application/json"
        accept = "application/json,*/*;q=0.8"
    else:
        # Prefer requested size; fall back to the other Fragment variant.
        primary = fragment_nft_preview_url(key, size=size_key)
        fallback = fragment_nft_preview_url(key, size="medium" if size_key == "large" else "large")
        base = f"https://nft.fragment.com/gift/{key}"
        urls = [primary, fallback, f"{base}.jpg"]
        cache_key = f"nft_frag_preview_v2:{key}:{size_key}"
        default_type = "image/jpeg"
        accept = "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"

    cache_control = "public, max-age=86400, stale-while-revalidate=604800, immutable"
    miss_key = cache_key + ":miss"

    cached = cache.get(cache_key)
    if isinstance(cached, (bytes, bytearray)) and cached:
        return _cached_media_response(
            request,
            bytes(cached),
            content_type=default_type,
            cache_control=cache_control,
        )

    if cache.get(miss_key):
        raise ClientError("NFT_UNAVAILABLE", "NFT media unavailable", 404)

    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; StarPay/1.0; +https://t.me)",
        "Accept": accept,
    }
    content: bytes | None = None
    content_type = default_type
    last_status = 0
    attempts = 0
    hard_404s = 0
    try:
        # Short per-attempt timeout: Fragment sometimes hangs on a variant.
        # Direct CDN — trust_env=False + empty mounts (never DataImpulse).
        from .outbound_proxy import direct_httpx_client

        with direct_httpx_client(
            timeout=httpx.Timeout(8.0, connect=4.0),
            follow_redirects=True,
            headers=headers,
        ) as client:
            for url in urls:
                try:
                    upstream = client.get(url)
                except Exception:  # noqa: BLE001
                    continue
                attempts += 1
                last_status = int(upstream.status_code)
                if last_status == 404:
                    hard_404s += 1
                if upstream.status_code != 200 or not upstream.content:
                    continue
                content = bytes(upstream.content)
                content_type = (upstream.headers.get("content-type") or default_type).split(";")[0].strip()
                break
    except Exception as exc:  # noqa: BLE001
        raise ClientError("NFT_UNAVAILABLE", "NFT media unavailable", 502) from exc

    if not content:
        # Hard Fragment 404s are sticky (hours). Transient/network misses stay short.
        permanent_miss = attempts > 0 and hard_404s == attempts
        cache.set(miss_key, "1", timeout=6 * 3600 if permanent_miss else 120)
        if permanent_miss and kind == "preview":
            # Broken CDN asset → drop from browse so list/detail stop thrashing.
            try:
                from .nft_catalog import soft_delist_by_slug

                soft_delist_by_slug(key)
            except Exception:  # noqa: BLE001
                pass
        raise ClientError(
            "NFT_UNAVAILABLE",
            f"NFT media unavailable ({last_status or 'error'})",
            404,
        )

    if kind == "lottie":
        if "json" not in content_type and not content_type.startswith("text/"):
            content_type = "application/json"
    elif not content_type.startswith("image/"):
        content_type = "image/jpeg"

    cache.set(cache_key, content, timeout=86400)
    return _cached_media_response(
        request,
        content,
        content_type=content_type,
        cache_control=cache_control,
    )


@router.get("/nfts/{slug}")
def nfts_detail(request, slug: str):
    user = _optional_user(request)
    cfg = get_or_create_app_config()
    if getattr(cfg, "nft_inventory_enabled", False):
        from .nft_inventory import get_marketplace_listed_nft, user_nft_to_api_dict

        # Unlisted / owned-by-someone-else custody rows → 404 (do not leak existence).
        row = get_marketplace_listed_nft(slug)
        out = user_nft_to_api_dict(row, viewer=user)
        out["purchase_available"] = bool(
            out["purchase_available"] and nft_purchase_available(config=cfg)
        )
        _attach_nft_prices([out], user=user)
        return out
    from .nft_catalog import is_nft_catalog_enabled

    if not is_nft_catalog_enabled(cfg):
        raise ClientError("NFT_UNAVAILABLE", "NFT catalog is disabled", 404)

    from django.core.cache import cache

    from .models import CollectibleGiftListing
    from .nft_catalog import listing_to_api_dict, soft_delist_listing

    key = str(slug or "").strip()
    listing = CollectibleGiftListing.objects.filter(slug=key, is_listed=True, stars_price__gt=0).first()
    if not listing:
        # Stale client cards after catalog sync — remember miss briefly.
        cache.set(f"nft_detail_miss:{key}", "1", timeout=300)
        orphan = CollectibleGiftListing.objects.filter(slug=key, is_listed=True).first()
        if orphan:
            soft_delist_listing(orphan)
        raise ClientError("NFT_UNAVAILABLE", "NFT not found", 404)
    out = listing_to_api_dict(listing)
    out["purchase_available"] = nft_purchase_available(config=cfg)
    _attach_nft_prices([out], user=user)
    return out


@router.post("/recipients/warm-gift")
def recipients_warm_gift(request, payload: WarmGiftRecipientIn):
    """Fire-and-forget: warm Telethon entity + privacy for the current user's @."""
    user = _require_user(request)
    handle = (getattr(user, "telegram_username", None) or "").strip().lstrip("@")
    if not handle:
        return {"ok": True, "skipped": True, "reason": "no_username"}
    gift_id = (payload.gift_id or "").strip() or None
    gift_kind = (payload.gift_kind or "unlimited").strip().lower() or "unlimited"
    try:
        from .tasks import warm_self_gift_recipient_task

        warm_self_gift_recipient_task.delay(int(user.id), gift_id, gift_kind)
    except Exception:  # noqa: BLE001
        import threading

        from .telethon_gifts import run_warm_self_gift_recipient_validate

        threading.Thread(
            target=run_warm_self_gift_recipient_validate,
            kwargs={
                "user_id": int(user.id),
                "gift_id": gift_id,
                "gift_kind": gift_kind,
            },
            daemon=True,
        ).start()
    return {"ok": True}


@router.post("/recipients/validate")
def recipients_validate(request, payload: ValidateRecipientIn):
    _require_user(request, mutation=True)
    from django.core.cache import cache

    asset = (payload.asset or "STARS").strip().upper() or "STARS"
    handle = (payload.username or "").strip().lstrip("@").lower()
    months = int(payload.months or 3) if asset == "PREMIUM" else 0
    gift_id = (payload.gift_id or "").strip() if asset == "GIFTS" else ""
    cache_key = f"recipient_validate_v3:{asset}:{handle}:{months}:{gift_id}"
    cached = cache.get(cache_key)
    if isinstance(cached, dict) and cached.get("ok"):
        return cached

    if asset in {"GIFTS", "NFT"}:
        from .telethon_gifts import resolve_gift_recipient

        gift_kind = "unique" if asset == "NFT" else "unlimited"
        info = resolve_gift_recipient(
            payload.username,
            gift_id=gift_id or None,
            gift_kind=gift_kind,
        )
    else:
        # STARS + PREMIUM blur: same Fragment ``searchStarsRecipient`` (per-@username cache).
        # Premium eligibility (``searchPremiumGiftRecipient``) runs at order/quote only.
        info = lookup_stars_recipient(payload.username)
    out = {
        "ok": True,
        "username": str(info.get("username") or "").lstrip("@") or payload.username,
        "name": info.get("name") or "",
        "photo_url": info.get("photo_url") or None,
        "telegram_id": info.get("telegram_id"),
    }
    cache.set(cache_key, out, timeout=300)
    return out


@router.post("/orders/quote")
def orders_quote(request, payload: QuoteIn):
    user = _optional_user(request)
    quote = build_quote(
        asset_symbol=payload.asset,
        fiat_currency=payload.fiat_currency,
        quantity=payload.quantity,
        amount_crypto=_parse_decimal(payload.amount_crypto, "amount_crypto"),
        amount_fiat=_parse_decimal(payload.amount_fiat, "amount_fiat"),
        user=user,
        gift_id=payload.gift_id,
        nft_slug=payload.nft_slug,
    )
    return serialize_quote_public(quote)


@router.post("/orders")
def orders_create(request, payload: CreateOrderIn):
    user = _require_user(request, mutation=True)
    qty = payload.quantity
    if qty is None and payload.amount_crypto:
        parsed = _parse_decimal(payload.amount_crypto, "amount_crypto")
        qty = int(parsed) if parsed is not None else None
    from .risk.fingerprint import KIND_CREATE_ORDER

    fp = _client_fingerprint(request, user=user, kind=KIND_CREATE_ORDER)
    order = create_buy_order(
        user=user,
        asset_symbol=payload.asset,
        fiat_currency=payload.fiat_currency,
        recipient=payload.recipient,
        idempotency_key=payload.idempotency_key,
        quantity=qty,
        amount_fiat=_parse_decimal(payload.amount_fiat, "amount_fiat"),
        gift_id=payload.gift_id,
        gift_anonymous=bool(payload.gift_anonymous),
        gift_message=(payload.gift_message or "")[:200],
        nft_slug=payload.nft_slug,
        client_fingerprint=fp,
    )
    return serialize_order(order)


@router.get("/orders")
def orders_list(request, page: int = 1, page_size: int = 20, status: str = ""):
    user = _require_user(request)
    from .services import expire_stale_pending_buy_orders_for_user

    expire_stale_pending_buy_orders_for_user(user)
    page = max(int(page or 1), 1)
    page_size = clamp_page_size(page_size)
    qs = BuyOrder.objects.filter(user=user).select_related("asset").prefetch_related("payments")
    status_filter = (status or "").strip().lower()
    if status_filter:
        statuses = [part.strip() for part in status_filter.split(",") if part.strip()]
        if len(statuses) == 1:
            qs = qs.filter(status=statuses[0])
        elif statuses:
            qs = qs.filter(status__in=statuses)
    total = qs.count()
    items = qs.order_by("-created_at")[(page - 1) * page_size : page * page_size]
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": [serialize_order(o) for o in items],
    }


@router.get("/orders/{order_id}")
def orders_detail(request, order_id: str):
    user = _require_user(request)
    order = (
        BuyOrder.objects.filter(id=order_id, user=user)
        .select_related("asset")
        .prefetch_related("payments")
        .first()
    )
    if not order:
        raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)
    from .services import expire_pending_buy_order_if_stale

    if expire_pending_buy_order_if_stale(order):
        order.refresh_from_db()
    return serialize_order(order)


@router.post("/orders/{order_id}/pay/mock")
def orders_pay_mock(request, order_id: str, payload: MockPayIn):
    """Dev-only. Production uses HUMO Telegram scrape → confirm_card_payment_match."""
    user = _require_user(request, mutation=True)
    order = mock_pay_order(user=user, order_id=order_id, idempotency_key=payload.idempotency_key)
    from .risk.gates import after_buy_order_paid

    payment = order.payments.order_by("-created_at").first()
    after_buy_order_paid(order, payment=payment)
    order.refresh_from_db()
    return serialize_order(order)


@router.post("/orders/{order_id}/checkout")
def orders_checkout(request, order_id: str, payload: CheckoutIn):
    """Start external checkout (Click / Payme / Whop / Prime). P2P uses the card pay page."""
    from .checkout import start_checkout
    from .risk.fingerprint import KIND_CHECKOUT

    user = _require_user(request, mutation=True)
    fp = _client_fingerprint(request, user=user, kind=KIND_CHECKOUT)
    return start_checkout(
        user=user, method=payload.method, order_id=order_id, client_fingerprint=fp
    )


@router.post("/orders/{order_id}/cancel")
def orders_cancel(request, order_id: str):
    user = _require_user(request, mutation=True)
    order = cancel_buy_order(user=user, order_id=order_id)
    return serialize_order(order)


@router.get("/ledger/reconcile")
def ledger_reconcile(request):
    user = _require_user(request)
    if not user.is_staff:
        raise ClientError("FORBIDDEN", "Forbidden", 403)
    credit = (
        TreasuryLedgerEntry.objects.filter(asset_symbol="USDT", entry_type=TreasuryLedgerEntry.CREDIT).aggregate(
            v=Sum("amount")
        )["v"]
        or Decimal("0")
    )
    debit = (
        TreasuryLedgerEntry.objects.filter(asset_symbol="USDT", entry_type=TreasuryLedgerEntry.DEBIT).aggregate(
            v=Sum("amount")
        )["v"]
        or Decimal("0")
    )
    return {
        "asset": "USDT",
        "credit": str(credit),
        "debit": str(debit),
        "balance": str(treasury_balance("USDT")),
        "calculated": str(credit - debit),
    }


@router.get("/wallet/transactions")
def wallet_transactions(request, page: int = 1, page_size: int = 20):
    """Future user-wallet history. Empty until wallet feature is enabled."""
    user = _require_user(request)
    page = max(int(page or 1), 1)
    page_size = clamp_page_size(page_size)
    qs = WalletLedgerEntry.objects.filter(user=user)
    total = qs.count()
    items = qs.order_by("-created_at")[(page - 1) * page_size : page * page_size]
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": [
            {
                "id": e.id,
                "entry_type": e.entry_type,
                "asset_symbol": e.asset_symbol,
                "amount": str(e.amount),
                "reason": e.reason,
                "created_at": e.created_at.isoformat(),
            }
            for e in items
        ],
    }


@router.get("/referral")
def referral_me(request):
    user = _require_user(request)
    from .rewards import referral_summary

    return referral_summary(user)


@router.post("/promo-codes/redeem")
def promo_codes_redeem(request, payload: PromoCodeRedeemIn):
    user = _require_user(request, mutation=True)
    from .promo_codes import redeem_promo_code

    return redeem_promo_code(user=user, code=(payload.code or "").strip())


@router.get("/leaderboards")
def leaderboards(request):
    """Top buyers by spend for the viewer’s local calendar day / week / month."""
    user = _optional_user(request)
    from .leaderboards import build_leaderboards

    return build_leaderboards(viewer=user)


@router.get("/leaderboards/referrals")
def leaderboards_referrals(request):
    """Weekly referral points board (prize mode when enabled in App Config)."""
    from .leaderboards import build_referral_leaderboards

    cfg = get_or_create_app_config()
    if not bool(getattr(cfg, "referral_prize_leaderboard_enabled", False)):
        from ninja.errors import HttpError

        raise HttpError(404, "Referral leaderboard is disabled")
    user = _optional_user(request)
    return build_referral_leaderboards(viewer=user)


@router.get("/referral/invitees")
def referral_invitees(request, page: int = 1, page_size: int = 20):
    user = _require_user(request)
    from .rewards import referral_invitees as list_invitees

    page = max(int(page or 1), 1)
    page_size = clamp_page_size(page_size)
    return list_invitees(user=user, page=page, page_size=page_size)


@router.get("/giveaway/tickets")
def giveaway_tickets_balance(request):
    """Authenticated giveaway ticket wallet snapshot."""
    user = _require_user(request)
    from .giveaway_tickets import tickets_snapshot

    return tickets_snapshot(user)


class GiveawayEnterIn(Schema):
    tickets: int
    idempotency_key: str | None = None


@router.get("/giveaways")
def giveaways_list(
    request,
    status: str = "active",
    scope: str = "all",
    sort: str = "date",
):
    user = _require_user(request)
    from .giveaways import list_giveaways_for_user, locale_from_request

    st = (status or "active").strip().lower()
    if st not in {"active", "completed"}:
        st = "active"
    sc = (scope or "all").strip().lower()
    if sc not in {"all", "mine"}:
        sc = "all"
    so = (sort or "date").strip().lower()
    if so not in {"date", "pool"}:
        so = "date"
    locale = locale_from_request(request)
    items = list_giveaways_for_user(user, status=st, scope=sc, sort=so, locale=locale)
    return {"items": items}


@router.get("/giveaways/{giveaway_id}")
def giveaways_detail(request, giveaway_id: str):
    user = _require_user(request)
    from .giveaways import get_giveaway_detail, locale_from_request

    locale = locale_from_request(request)
    return get_giveaway_detail(giveaway_id, user, locale=locale)


@router.post("/giveaways/{giveaway_id}/enter")
def giveaways_enter(request, giveaway_id: str, payload: GiveawayEnterIn):
    user = _require_user(request, mutation=True)
    from .giveaways import spend_tickets_for_entry
    from .models import Giveaway

    giveaway = (
        Giveaway.objects.filter(pk=giveaway_id, status=Giveaway.STATUS_ACTIVE).first()
    )
    if giveaway is None:
        raise ClientError("NOT_FOUND", "Giveaway not found", 404)

    return spend_tickets_for_entry(
        user,
        giveaway,
        int(payload.tickets),
        idempotency_key=(payload.idempotency_key or "").strip(),
    )


@router.get("/rewards")
def rewards_balance(request):
    user = _require_user(request)
    from .rewards import (
        REWARD_ASSET,
        effective_reward_withdraw_max,
        effective_reward_withdraw_min,
        get_or_create_reward_balance,
    )

    bal = get_or_create_reward_balance(user)
    cfg = get_or_create_app_config()
    from .balance_topup import get_user_pending_balance_topup, serialize_balance_topup

    pending_topup = get_user_pending_balance_topup(user=user)
    return {
        "asset_symbol": REWARD_ASSET,
        "available": str(bal.available),
        "lifetime_earned": str(bal.lifetime_earned),
        "lifetime_withdrawn": str(bal.lifetime_withdrawn),
        "withdraw_enabled": bool(cfg.reward_withdraw_enabled),
        "withdraw_min": str(effective_reward_withdraw_min()),
        "withdraw_max": str(effective_reward_withdraw_max()),
        "pending_topup": None if not pending_topup else serialize_balance_topup(pending_topup),
    }


@router.get("/rewards/ledger")
def rewards_ledger(request, page: int = 1, page_size: int = 20, entry_type: str = ""):
    user = _require_user(request)
    from .models import RewardLedgerEntry
    from .rewards import serialize_reward_ledger_entry

    page = max(int(page or 1), 1)
    page_size = clamp_page_size(page_size)
    qs = RewardLedgerEntry.objects.filter(user=user).select_related("crypto_operation")
    et = (entry_type or "").strip().lower()
    if et in {RewardLedgerEntry.CREDIT, RewardLedgerEntry.DEBIT}:
        qs = qs.filter(entry_type=et)
    total = qs.count()
    items = qs.order_by("-created_at")[(page - 1) * page_size : page * page_size]
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": [serialize_reward_ledger_entry(e) for e in items],
    }


@router.get("/balance/topup/quote")
def balance_topup_quote(request, quantity: int = 50):
    user = _require_user(request)
    from .balance_topup import quote_balance_topup

    _ = user
    return quote_balance_topup(quantity=int(quantity or 0))


@router.post("/balance/topup")
def balance_topup_create(request, payload: BalanceTopupIn):
    user = _require_user(request, mutation=True)
    from .balance_topup import create_balance_topup, serialize_balance_topup
    from .risk.fingerprint import KIND_CREATE_TOPUP

    fp = _client_fingerprint(request, user=user, kind=KIND_CREATE_TOPUP)
    op = create_balance_topup(
        user=user,
        quantity=int(payload.quantity),
        idempotency_key=payload.idempotency_key or "",
        client_fingerprint=fp,
    )
    return serialize_balance_topup(op)


@router.get("/balance/topup/{operation_id}")
def balance_topup_detail(request, operation_id: str):
    user = _require_user(request)
    from .balance_topup import serialize_balance_topup
    from .models import CryptoOperation

    op = (
        CryptoOperation.objects.filter(
            id=operation_id,
            user=user,
            op_type=CryptoOperation.OP_BALANCE_TOPUP,
        )
        .prefetch_related("payments__card")
        .first()
    )
    if not op:
        raise ClientError("OPERATION_NOT_FOUND", "Top-up not found", 404)
    return serialize_balance_topup(op)


@router.post("/balance/topup/{operation_id}/cancel")
def balance_topup_cancel(request, operation_id: str):
    user = _require_user(request, mutation=True)
    from .balance_topup import cancel_balance_topup, serialize_balance_topup

    op = cancel_balance_topup(user=user, operation_id=operation_id)
    return serialize_balance_topup(op)


@router.post("/balance/topup/{operation_id}/checkout")
def balance_topup_checkout(request, operation_id: str, payload: CheckoutIn):
    """Start Click/Payme/… checkout for a pending balance top-up (P2P restores card pay)."""
    from .checkout import start_checkout
    from .risk.fingerprint import KIND_CHECKOUT

    user = _require_user(request, mutation=True)
    fp = _client_fingerprint(request, user=user, kind=KIND_CHECKOUT)
    return start_checkout(
        user=user,
        method=payload.method,
        crypto_operation_id=operation_id,
        client_fingerprint=fp,
    )


@router.post("/rewards/withdraw")
def rewards_withdraw(request, payload: RewardWithdrawIn):
    user = _require_user(request, mutation=True)
    from .rewards import create_reward_withdraw, serialize_crypto_operation
    from .risk.fingerprint import KIND_CREATE_WITHDRAW
    from .tasks import execute_crypto_operation_task

    amount = _parse_decimal(payload.amount, "amount")
    if amount is None:
        raise ClientError("INVALID_AMOUNT", "Invalid amount", 400)
    fp = _client_fingerprint(request, user=user, kind=KIND_CREATE_WITHDRAW)
    op = create_reward_withdraw(
        user=user,
        amount=amount,
        destination_address=payload.destination_address,
        idempotency_key=payload.idempotency_key or "",
        client_fingerprint=fp,
    )
    execute_crypto_operation_task.delay(str(op.id))
    return serialize_crypto_operation(op)


@router.get("/rewards/operations")
def rewards_operations(request, page: int = 1, page_size: int = 20):
    user = _require_user(request)
    from .models import CryptoOperation
    from .rewards import serialize_crypto_operation

    page = max(int(page or 1), 1)
    page_size = clamp_page_size(page_size)
    qs = CryptoOperation.objects.filter(user=user)
    total = qs.count()
    items = qs.order_by("-created_at")[(page - 1) * page_size : page * page_size]
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": [serialize_crypto_operation(op) for op in items],
    }


@router.get("/rewards/claimable")
def rewards_claimable(request, page: int = 1, page_size: int = 20):
    user = _require_user(request)
    from .rewards import list_claimable

    page = max(int(page or 1), 1)
    page_size = clamp_page_size(page_size)
    return list_claimable(user=user, page=page, page_size=page_size)


@router.post("/rewards/claim")
def rewards_claim(request, payload: RewardClaimIn):
    user = _require_user(request, mutation=True)
    from .rewards import claim_rewards

    return claim_rewards(user=user, ids=payload.ids or None)


@router.get("/spend-gifts")
def spend_gifts_list(request):
    user = _require_user(request)
    from .spend_gift_rewards import list_spend_gift_progress

    locale = (getattr(user, "locale", None) or "en").lower()[:2]
    return list_spend_gift_progress(user, locale=locale)


@router.get("/spend-gifts/tiers/{tier_id}")
def spend_gifts_tier_detail(request, tier_id: str):
    user = _require_user(request)
    from .spend_gift_rewards import get_tier_detail

    locale = (getattr(user, "locale", None) or "en").lower()[:2]
    return get_tier_detail(user, tier_id, locale=locale)


@router.post("/spend-gifts/claim")
def spend_gifts_claim(request, payload: SpendGiftClaimIn):
    user = _require_user(request, mutation=True)
    from .spend_gift_rewards import create_spend_gift_claim, serialize_claim
    from .tasks import execute_spend_gift_claim_task

    locale = (getattr(user, "locale", None) or "en").lower()[:2]
    claim = create_spend_gift_claim(
        user=user,
        tier_id=(payload.tier_id or "").strip(),
        recipient=(payload.recipient or "").strip(),
        anonymous=bool(payload.anonymous),
        message=(payload.message or "").strip(),
    )
    execute_spend_gift_claim_task.delay(str(claim.id))
    return serialize_claim(claim, locale=locale)


@router.get("/spend-gifts/claims/{claim_id}")
def spend_gifts_claim_detail(request, claim_id: str):
    user = _require_user(request)
    from .models import SpendGiftClaim
    from .spend_gift_rewards import serialize_claim

    claim = (
        SpendGiftClaim.objects.filter(id=claim_id, user=user)
        .select_related("telegram_gift", "tier")
        .first()
    )
    if not claim:
        raise ClientError("SPEND_GIFT_NOT_FOUND", "Claim not found", 404)
    locale = (getattr(user, "locale", None) or "en").lower()[:2]
    return serialize_claim(claim, locale=locale)


@router.get("/subscriptions/plans")
def subscriptions_plans(request):
    _optional_user(request)
    from .models import SubscriptionPlan
    from .subscriptions import serialize_subscription_plan

    rows = SubscriptionPlan.objects.filter(is_enabled=True).order_by("sort_order", "id")
    return {"items": [serialize_subscription_plan(p) for p in rows]}


@router.get("/subscriptions/me")
def subscriptions_me(request):
    user = _require_user(request)
    from .models import SubscriptionOrder
    from .subscriptions import (
        get_active_subscription,
        serialize_active_subscription_plan,
        serialize_subscription_order,
    )

    active = get_active_subscription(user)
    pending = (
        SubscriptionOrder.objects.select_related("plan")
        .filter(user=user, status=SubscriptionOrder.STATUS_PENDING_PAYMENT)
        .order_by("-created_at")
        .first()
    )
    return {
        "active": (
            None
            if not active
            else {
                "plan": serialize_active_subscription_plan(active),
                "starts_at": active.starts_at.isoformat(),
                "ends_at": active.ends_at.isoformat(),
                "status": active.status,
            }
        ),
        "pending_order": None if not pending else serialize_subscription_order(pending),
    }


@router.post("/subscriptions/orders")
def subscriptions_create(request, payload: SubscriptionOrderIn):
    user = _require_user(request, mutation=True)
    from .risk.fingerprint import KIND_CREATE_SUBSCRIPTION
    from .subscriptions import create_subscription_order, serialize_subscription_order

    fp = _client_fingerprint(request, user=user, kind=KIND_CREATE_SUBSCRIPTION)
    order = create_subscription_order(
        user=user,
        plan_code=payload.plan_code,
        idempotency_key=payload.idempotency_key,
        client_fingerprint=fp,
    )
    return serialize_subscription_order(order)


@router.get("/subscriptions/orders/{order_id}")
def subscriptions_get(request, order_id: str):
    user = _require_user(request)
    from .models import SubscriptionOrder
    from .subscriptions import serialize_subscription_order

    order = SubscriptionOrder.objects.select_related("plan").filter(id=order_id, user=user).first()
    if not order:
        raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)
    return serialize_subscription_order(order)


@router.post("/subscriptions/orders/{order_id}/cancel")
def subscriptions_cancel(request, order_id: str):
    user = _require_user(request, mutation=True)
    from .subscriptions import cancel_subscription_order, serialize_subscription_order

    order = cancel_subscription_order(user=user, order_id=order_id)
    return serialize_subscription_order(order)


@router.post("/subscriptions/orders/{order_id}/pay/mock")
def subscriptions_pay_mock(request, order_id: str, payload: MockPayIn):
    user = _require_user(request, mutation=True)
    from .subscriptions import mock_pay_subscription_order, serialize_subscription_order

    order = mock_pay_subscription_order(
        user=user, order_id=order_id, idempotency_key=payload.idempotency_key or ""
    )
    return serialize_subscription_order(order)


@router.post("/subscriptions/orders/{order_id}/checkout")
def subscriptions_checkout(request, order_id: str, payload: CheckoutIn):
    from .checkout import start_checkout
    from .risk.fingerprint import KIND_CHECKOUT

    user = _require_user(request, mutation=True)
    fp = _client_fingerprint(request, user=user, kind=KIND_CHECKOUT)
    return start_checkout(
        user=user,
        method=payload.method,
        subscription_order_id=order_id,
        client_fingerprint=fp,
    )


@router.post("/webhooks/inpay/")
def webhook_inpay(request):
    """inPAY callback — optional SALT/HMAC, settle only after merchant API confirms paid."""
    import json

    from .checkout import settle_inpay_if_remote_paid
    from .models import Payment
    from .ops_alerts import enqueue_ops_loss_alert
    from .payment_methods import inpay_configured, resolve_inpay_webhook_secret
    from .providers import inpay

    def _truthy_paid_flag(value) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value == 1
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "paid", "success", "succeeded"}
        return False

    def _event_is_success(event_name: str) -> bool:
        # Exact tokens only — never substring ("unsuccessful" contains "success").
        if not event_name:
            return False
        if event_name in {"payment.success", "payment.succeeded", "success", "paid", "succeeded"}:
            return True
        return event_name.endswith(".success") or event_name.endswith(".succeeded")

    raw = request.body.decode("utf-8") if request.body else ""
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError as exc:
        raise ClientError("INVALID_REQUEST", "Invalid JSON", 400) from exc

    if not isinstance(data, dict):
        raise ClientError("INVALID_REQUEST", "Invalid JSON", 400)

    payload = data.get("data") if isinstance(data.get("data"), dict) else data
    status = str(payload.get("status") or data.get("status") or "").lower().strip()
    event = str(
        payload.get("event") or data.get("event") or request.headers.get("X-InPAY-Event") or ""
    ).lower().strip()
    is_paid = _truthy_paid_flag(payload.get("is_paid")) or _truthy_paid_flag(data.get("is_paid"))
    status_ok = status in {"success", "paid", "succeeded"}
    if not status_ok and not is_paid and not _event_is_success(event):
        return {"ok": True}

    if not inpay_configured():
        enqueue_ops_loss_alert(
            kind="inpay:webhook_merchant_missing",
            text=(
                "🚨 inPAY webhook received but merchant id/token not configured\n"
                "Cannot confirm payment via GET /transactions — callbacks ignored."
            ),
            ttl_sec=60 * 60,
        )
        raise ClientError("FORBIDDEN", "inPAY merchant not configured", 503)

    secret = resolve_inpay_webhook_secret()
    header_sig = request.headers.get("X-InPAY-Signature", "")
    if secret:
        if not inpay.verify_webhook_signature(raw, header_sig, payload=data):
            enqueue_ops_loss_alert(
                kind="inpay:webhook_bad_signature",
                text=(
                    "🚨 inPAY webhook rejected: invalid signature\n"
                    "Check INPAY_WEBHOOK_SECRET / kassa SALT matches the merchant dashboard.\n"
                    f"Body bytes: {len(raw.encode('utf-8')) if raw else 0}"
                ),
                ttl_sec=15 * 60,
            )
            raise ClientError("FORBIDDEN", "Invalid signature", 401)
    else:
        # SALT optional: settle still requires authenticated GET /transactions.
        enqueue_ops_loss_alert(
            kind="inpay:webhook_secret_missing",
            text=(
                "ℹ️ inPAY webhook SALT/secret not set — verifying paid status via merchant API only.\n"
                "Optional: set kassa SALT in admin (inPAY webhook secret) for an extra signature check."
            ),
            ttl_sec=6 * 60 * 60,
        )

    our_id = str(
        payload.get("order_id")
        or payload.get("merchant_order_id")
        or data.get("order_id")
        or ""
    )
    provider_ref = str(
        payload.get("id")
        or payload.get("transaction_id")
        or data.get("id")
        or our_id
    )
    paid_amount = payload.get("amount")
    if paid_amount is None:
        paid_amount = payload.get("sum") or payload.get("paid_amount") or data.get("amount")

    inpay_providers = [Payment.PROVIDER_INPAY_CLICK, Payment.PROVIDER_INPAY_PAYME]

    def _uuid_or_none(raw: str):
        import uuid as _uuid

        try:
            return _uuid.UUID(str(raw))
        except (ValueError, TypeError, AttributeError):
            return None

    payment = None
    # Prefer pending rows so a cancelled sibling never blocks settle of the live invoice.
    # inPAY webhook order_id is often their 16-hex invoice id (not our Payment UUID).
    our_uuid = _uuid_or_none(our_id)
    if our_uuid:
        payment = Payment.objects.filter(id=our_uuid, status=Payment.STATUS_PENDING).first()
    if not payment and provider_ref:
        payment = (
            Payment.objects.filter(
                provider__in=inpay_providers,
                provider_ref=provider_ref,
                status=Payment.STATUS_PENDING,
            )
            .order_by("-created_at")
            .first()
        )
    if not payment and our_id:
        # inPAY may echo its own order_id while we stored it as provider_ref.
        payment = (
            Payment.objects.filter(
                provider__in=inpay_providers,
                provider_ref=our_id,
                status=Payment.STATUS_PENDING,
            )
            .order_by("-created_at")
            .first()
        )
    # Late pay after method switch: local row cancelled/expired but URL still paid.
    if not payment and provider_ref:
        payment = (
            Payment.objects.filter(
                provider__in=inpay_providers,
                provider_ref=provider_ref,
                status__in=[Payment.STATUS_CANCELLED, Payment.STATUS_EXPIRED],
            )
            .order_by("-created_at")
            .first()
        )
    if not payment and our_id:
        payment = (
            Payment.objects.filter(
                provider__in=inpay_providers,
                provider_ref=our_id,
                status__in=[Payment.STATUS_CANCELLED, Payment.STATUS_EXPIRED],
            )
            .order_by("-created_at")
            .first()
        )
    if not payment and our_uuid:
        # Fallback: succeeded (idempotent) or other statuses for confirm recover/reject.
        payment = Payment.objects.filter(id=our_uuid).first()
    if not payment:
        # Idempotent: already settled for this ref.
        already = None
        if provider_ref:
            already = (
                Payment.objects.filter(
                    provider__in=inpay_providers,
                    provider_ref=provider_ref,
                    status=Payment.STATUS_SUCCEEDED,
                )
                .order_by("-created_at")
                .first()
            )
        if not already and our_id:
            already = (
                Payment.objects.filter(
                    provider__in=inpay_providers,
                    provider_ref=our_id,
                    status=Payment.STATUS_SUCCEEDED,
                )
                .order_by("-created_at")
                .first()
            )
        if already:
            return {"ok": True}

        enqueue_ops_loss_alert(
            kind=f"inpay:webhook_unmatched:{provider_ref or our_id or paid_amount}",
            text=(
                "💸 inPAY paid webhook with no matching pending payment\n"
                f"Order/id: {(our_id or '—')[:80]}\n"
                f"Provider ref: {(provider_ref or '—')[:80]}\n"
                f"Amount: {paid_amount if paid_amount is not None else '—'}\n"
                f"Method: {str(payload.get('payment_method') or data.get('payment_method') or '—')[:40]}\n"
                "Client may have been charged after cancel/expire/method switch. "
                "If order still pending, confirm_provider recovers; else reconcile manually "
                "(no auto-refund)."
            ),
            ttl_sec=10 * 60,
        )
        # 404 so provider may retry briefly if our create raced the callback.
        raise ClientError("PAYMENT_NOT_FOUND", "Payment not found", 404)

    # Method must match what we created (click vs payme) when provider reports it.
    reported_method = str(payload.get("payment_method") or data.get("payment_method") or "").lower()
    if reported_method == "click" and payment.provider != Payment.PROVIDER_INPAY_CLICK:
        enqueue_ops_loss_alert(
            kind=f"inpay:webhook_provider_mismatch:{payment.id}",
            text=(
                "💳 inPAY webhook provider mismatch after charge\n"
                f"Payment: {payment.id}\n"
                f"Local provider: {payment.provider}\n"
                f"Reported method: {reported_method}\n"
                "Settlement blocked — reconcile manually."
            ),
            ttl_sec=30 * 60,
        )
        raise ClientError("PAYMENT_PROVIDER_MISMATCH", "Payment provider mismatch", 400)
    if reported_method == "payme" and payment.provider != Payment.PROVIDER_INPAY_PAYME:
        enqueue_ops_loss_alert(
            kind=f"inpay:webhook_provider_mismatch:{payment.id}",
            text=(
                "💳 inPAY webhook provider mismatch after charge\n"
                f"Payment: {payment.id}\n"
                f"Local provider: {payment.provider}\n"
                f"Reported method: {reported_method}\n"
                "Settlement blocked — reconcile manually."
            ),
            ttl_sec=30 * 60,
        )
        raise ClientError("PAYMENT_PROVIDER_MISMATCH", "Payment provider mismatch", 400)

    # Authoritative settle: merchant-authenticated GET /transactions (not webhook body).
    settled = settle_inpay_if_remote_paid(
        payment,
        metadata={"inpay_webhook": payload},
    )
    if settled is None:
        # Race or API blip — ask inPAY to retry (non-200).
        raise ClientError("PAYMENT_PENDING", "Awaiting provider confirmation", 503)
    return {"ok": True}


@router.post("/webhooks/whop/")
def webhook_whop(request):
    """Whop payment.succeeded — Standard Webhooks signature + amount check."""
    import json

    from django.conf import settings

    from .checkout import confirm_provider_payment
    from .models import Payment
    from .webhook_security import verify_standard_webhook

    from .payment_methods import resolve_whop_api_key, resolve_whop_webhook_secret

    raw = request.body.decode("utf-8") if request.body else ""
    secret = resolve_whop_webhook_secret()
    if not secret:
        # Refuse unsigned settlements in all environments when Whop is configured.
        if resolve_whop_api_key():
            raise ClientError("FORBIDDEN", "Whop webhook secret not configured", 503)
        return {"ok": True}

    headers = {k: v for k, v in request.headers.items()}
    if not verify_standard_webhook(raw_body=raw, headers=headers, secret=secret):
        raise ClientError("FORBIDDEN", "Invalid signature", 401)

    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError as exc:
        raise ClientError("INVALID_REQUEST", "Invalid JSON", 400) from exc

    event_type = str(data.get("type") or data.get("event") or "")
    if event_type and event_type != "payment.succeeded":
        return {"ok": True}

    payload = data.get("data") if isinstance(data.get("data"), dict) else data
    meta = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    payment_id = str(meta.get("payment_id") or "")
    provider_ref = str(payload.get("id") or "")
    paid_amount = (
        payload.get("total")
        or payload.get("amount")
        or payload.get("usd_total")
        or payload.get("final_amount")
    )
    if not payment_id:
        return {"ok": True}
    try:
        payment = Payment.objects.filter(id=payment_id).first()
    except (ValueError, TypeError):
        payment = None
    if not payment:
        return {"ok": True}
    if paid_amount is None:
        raise ClientError("INVALID_REQUEST", "Missing paid amount", 400)
    confirm_provider_payment(
        payment=payment,
        provider_ref=provider_ref or str(payment.id),
        metadata={"whop": payload},
        expected_amount=paid_amount,
        expected_currency="USD",
        allowed_providers={Payment.PROVIDER_WHOP},
    )
    return {"ok": True}


@router.post("/webhooks/prime/")
def webhook_prime(request):
    """PrimePayments order_payed — MD5 signature + amount check."""
    from .checkout import confirm_provider_payment
    from .models import Payment
    from .providers import prime

    data = {}
    if request.content_type and "json" in request.content_type:
        import json

        try:
            data = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            data = {}
    else:
        data = {k: request.POST.get(k) for k in request.POST.keys()}

    action = str(data.get("action") or "")
    if action == "order_cancel":
        return HttpResponse("OK")
    if action != "order_payed":
        return HttpResponse("OK")

    order_id = str(data.get("orderID") or data.get("order_id") or "")
    pay_way = str(data.get("payWay") or "")
    inner_id = str(data.get("innerID") or data.get("inner_id") or "")
    sum_value = str(data.get("sum") or "")
    webmaster_profit = str(data.get("webmaster_profit") or "")
    sign = str(data.get("sign") or "")
    currency = str(data.get("currency") or "RUB").upper()

    if not prime.verify_payed_sign(
        order_id=order_id,
        pay_way=pay_way,
        inner_id=inner_id,
        sum_value=sum_value,
        webmaster_profit=webmaster_profit,
        sign=sign,
    ):
        raise ClientError("FORBIDDEN", "Invalid signature", 401)

    payment = None
    if inner_id:
        try:
            payment = Payment.objects.filter(id=inner_id).first()
        except (ValueError, TypeError):
            payment = None
    if not payment and order_id:
        payment = (
            Payment.objects.filter(provider=Payment.PROVIDER_PRIME, provider_ref=order_id)
            .order_by("-created_at")
            .first()
        )
    if payment:
        confirm_provider_payment(
            payment=payment,
            provider_ref=order_id or str(payment.id),
            metadata={"prime": data},
            expected_amount=sum_value,
            expected_currency=currency or "RUB",
            allowed_providers={Payment.PROVIDER_PRIME},
        )
    return HttpResponse("OK")


@router.get("/tasks")
def tasks_list(request, page: int = 1, page_size: int = 20, tab: str = ""):
    user = _require_user(request)
    from .task_progress import list_tasks_for_user

    page = max(int(page or 1), 1)
    page_size = clamp_page_size(page_size)
    return list_tasks_for_user(user=user, page=page, page_size=page_size, tab=tab or "")


@router.post("/tasks/bot-open")
def tasks_bot_open(request):
    user = _require_user(request, mutation=True)
    from .task_progress import ping_bot_open

    return ping_bot_open(user=user)


@router.post("/tasks/{code}/verify")
def tasks_verify(request, code: str):
    user = _require_user(request, mutation=True)
    from .task_progress import verify_channel_join

    return verify_channel_join(user=user, code=code)


@router.post("/analytics/events")
def analytics_events(request, payload: AnalyticsIn):
    user = None
    try:
        user = _require_user(request)
    except ClientError:
        user = None
    events = payload.events or []
    maybe_snapshot_session_start(request, user=user, events=events)
    written = enqueue_analytics_events(
        user_id=user.id if user is not None else None,
        events=events,
    )
    return {"accepted": written}


@router.get("/sse/ticket")
def sse_ticket(request):
    user = _require_user(request)
    ticket = issue_sse_ticket(user.id, secret=sse_signing_secret())
    return {"ticket": ticket}


@router.get("/sse/stream")
def sse_stream(request, ticket: str = ""):
    raw = (ticket or request.GET.get("ticket") or "").strip()
    user_id = verify_sse_ticket(raw, secret=sse_signing_secret())
    if user_id is None:
        raise ClientError("AUTH_REQUIRED", "Authentication required", 401)
    response = StreamingHttpResponse(iter_user_event_stream(user_id), content_type="text/event-stream")
    response["Cache-Control"] = "no-store"
    response["X-Accel-Buffering"] = "no"
    return response


api.add_router("", router)
api.add_router("/internal/ops", ops_router)


@api.exception_handler(ClientError)
def client_error_handler(request, exc: ClientError):
    try:
        from .ops_alerts import maybe_enqueue_client_ops_alert

        maybe_enqueue_client_ops_alert(
            code=exc.code,
            message=exc.client_message,
            path=getattr(request, "path", "") or "",
            status_code=exc.status_code,
        )
    except Exception:  # noqa: BLE001
        logger.exception("client_ops_alert_hook_failed")
    try:
        from .risk.events import record_blocked_attempt

        record_blocked_attempt(
            request,
            code=exc.code,
            message=exc.client_message,
            status_code=exc.status_code,
        )
    except Exception:  # noqa: BLE001
        logger.exception("blocked_attempt_hook_failed")
    return api.create_response(
        request,
        {"code": exc.code, "client_message": exc.client_message, "meta_safe": {}},
        status=exc.status_code,
    )


@api.exception_handler(NinjaValidationError)
def validation_error_handler(request, exc: NinjaValidationError):
    return api.create_response(
        request,
        {"code": "VALIDATION_ERROR", "client_message": "Invalid request", "meta_safe": {"errors": exc.errors}},
        status=422,
    )


@api.exception_handler(IntegrityError)
def integrity_error_handler(request, exc: IntegrityError):
    logger.warning("api_integrity_error path=%s err=%s", getattr(request, "path", ""), str(exc)[:200])
    return api.create_response(
        request,
        {
            "code": "OPERATION_BUSY",
            "client_message": "Please try again in a moment",
            "meta_safe": {},
        },
        status=503,
    )


@api.exception_handler(Exception)
def unhandled_exception_handler(request, exc: Exception):
    # Keep Django/Ninja control-flow exceptions on their normal paths.
    from django.core.exceptions import PermissionDenied
    from django.http import Http404

    if isinstance(
        exc,
        (ClientError, NinjaValidationError, IntegrityError, Http404, PermissionDenied),
    ):
        raise
    logger.exception("api_unhandled_error path=%s", getattr(request, "path", ""))
    try:
        from .ops_alerts import maybe_enqueue_client_ops_alert

        maybe_enqueue_client_ops_alert(
            code="INTERNAL_ERROR",
            message="Unhandled server error",
            path=getattr(request, "path", "") or "",
            status_code=500,
        )
    except Exception:  # noqa: BLE001
        logger.exception("internal_ops_alert_hook_failed")
    # Match config.handlers.handler500 shape — never include traceback in JSON.
    return api.create_response(
        request,
        {"code": "INTERNAL_ERROR", "client_message": "Something went wrong", "meta_safe": {}},
        status=500,
    )
