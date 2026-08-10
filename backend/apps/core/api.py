from decimal import Decimal, InvalidOperation
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Sum
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from ninja import NinjaAPI, Router, Schema
from ninja.errors import ValidationError as NinjaValidationError
from pydantic import Field

from . import fragment_client
from .access import enforce_client_access
from .analytics import enqueue_analytics_events
from .crypto import issue_sse_ticket, sse_signing_secret, verify_internal_token, verify_sse_ticket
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
    attach_referral_if_needed,
    build_quote,
    cancel_buy_order,
    create_buy_order,
    ensure_referral_code,
    fiat_amounts_for_gift_stars,
    fulfill_order,
    get_or_create_app_config,
    list_stars_packages,
    lookup_premium_recipient,
    lookup_stars_recipient,
    mock_pay_order,
    nft_purchase_available,
    serialize_order,
    serialize_quote_public,
    stars_bounds,
    stars_usdt_cost_linear,
    treasury_balance,
    validate_recipient_username,
    PRODUCT_NFT,
    buy_margin_for_product,
    apply_buy_margin,
    usdt_to_fiat,
)
from .sse import iter_user_event_stream
from .telegram_auth import verify_telegram_webapp_init_data

User = get_user_model()
api = NinjaAPI(title="StarPay API", csrf=False)
router = Router()


class TGAuthIn(Schema):
    referral_code: str | None = None
    timezone: str | None = None


class ProfileUpdateIn(Schema):
    locale: str | None = None
    preferred_currency: str | None = None
    timezone: str | None = None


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
    recipient: str
    idempotency_key: str
    quantity: int | None = None
    amount_crypto: str | None = None
    amount_fiat: str | None = None
    gift_id: str | None = None
    gift_anonymous: bool = False
    gift_message: str = ""
    nft_slug: str | None = None


class ValidateRecipientIn(Schema):
    username: str
    asset: str = "STARS"
    months: int | None = None
    gift_id: str | None = None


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


def _require_user(request, *, mutation: bool = False):
    token = extract_access_token(request)
    if not token:
        raise ClientError("AUTH_REQUIRED", "Authentication required", 401)
    try:
        payload = decode_token(token, expected_type="access")
    except ValueError as exc:
        raise ClientError("AUTH_REQUIRED", "Authentication required", 401) from exc
    user = User.objects.filter(id=payload.get("user_id")).first()
    if not user:
        raise ClientError("AUTH_REQUIRED", "Authentication required", 401)
    enforce_client_access(user=user, path=request.path, method=request.method)
    if mutation and request.method.upper() not in {"POST", "PUT", "PATCH", "DELETE"}:
        raise ClientError("METHOD_NOT_ALLOWED", "Method not allowed", 405)
    return user


def _user_payload(user) -> dict:
    """Only fields the Mini App reads (auth, locale, timezone, currency, username)."""
    from .rewards import get_or_create_reward_balance

    link = ensure_referral_code(user)
    bal = get_or_create_reward_balance(user)
    return {
        "id": user.id,
        "telegram_id": user.telegram_id,
        "telegram_username": user.telegram_username or "",
        "telegram_first_name": user.telegram_first_name or "",
        "telegram_last_name": user.telegram_last_name or "",
        "locale": user.locale,
        "timezone": user.timezone,
        "preferred_currency": user.preferred_currency,
        "referral_code": link.code,
        "reward_stars": str(bal.available),
    }


def _normalize_locale(language_code: str | None) -> str:
    raw = (language_code or "").strip().lower().replace("_", "-")
    primary = raw.split("-", 1)[0] if raw else "en"
    return primary if primary in {"en", "ru", "uz"} else "en"


def _detect_currency(*, timezone_name: str | None) -> str:
    from .currency_detect import detect_preferred_currency

    return detect_preferred_currency(timezone_name=timezone_name)


def _normalize_telegram_username(value: str | None) -> str:
    return (value or "").lstrip("@").strip()[:32]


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


def _sync_telegram_profile(
    user,
    *,
    first_name: str | None = None,
    last_name: str | None = None,
    telegram_username: str | None = None,
    locale: str | None = None,
    timezone_name: str | None = None,
) -> list[str]:
    """Update mutable Telegram profile fields only (never Django username / first_name / last_name)."""
    updated: list[str] = []
    if first_name is not None:
        fn = (first_name or "")[:150]
        if fn != (user.telegram_first_name or ""):
            user.telegram_first_name = fn
            updated.append("telegram_first_name")
    if last_name is not None:
        ln = (last_name or "")[:150]
        if ln != (user.telegram_last_name or ""):
            user.telegram_last_name = ln
            updated.append("telegram_last_name")
    if telegram_username is not None:
        handle = _normalize_telegram_username(telegram_username)
        if handle != (user.telegram_username or ""):
            user.telegram_username = handle
            updated.append("telegram_username")
    if locale:
        loc = _normalize_locale(locale)
        if loc != (user.locale or ""):
            user.locale = loc
            updated.append("locale")
    if timezone_name:
        tz = timezone_name.strip()[:64]
        if tz and tz != (user.timezone or ""):
            user.timezone = tz
            updated.append("timezone")
    return updated


def _maybe_sync_user_from_init_data(request, user) -> None:
    init_data = (request.headers.get("X-Telegram-Init-Data") or "").strip()
    if not init_data or not user.telegram_id:
        return
    try:
        tg_user = verify_telegram_webapp_init_data(init_data)
    except ClientError:
        return
    if int(tg_user["id"]) != int(user.telegram_id):
        return
    updated = _sync_telegram_profile(
        user,
        first_name=tg_user.get("first_name"),
        last_name=tg_user.get("last_name"),
        telegram_username=tg_user.get("username"),
        locale=tg_user.get("language_code"),
    )
    if updated:
        user.save(update_fields=updated)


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


@router.post("/auth/telegram")
def auth_telegram(request, payload: TGAuthIn):
    enforce_client_access(user=None, path=request.path, method=request.method)
    init_data = (request.headers.get("X-Telegram-Init-Data") or "").strip()
    tg_user = verify_telegram_webapp_init_data(init_data)
    telegram_id = int(tg_user["id"])
    locale = _normalize_locale(tg_user.get("language_code"))
    first_name = tg_user.get("first_name")
    last_name = tg_user.get("last_name")
    telegram_username = tg_user.get("username")
    timezone_name = (payload.timezone or "").strip()[:64]
    preferred_currency = _detect_currency(timezone_name=timezone_name)
    user, created = User.objects.get_or_create(
        telegram_id=telegram_id,
        defaults={
            "username": f"tg_{telegram_id}",
            "telegram_first_name": (first_name or "")[:150],
            "telegram_last_name": (last_name or "")[:150],
            "telegram_username": _normalize_telegram_username(telegram_username),
            "locale": locale,
            "timezone": timezone_name or "UTC",
            "preferred_currency": preferred_currency,
        },
    )
    if user.is_blocked:
        raise ClientError("USER_BLOCKED", "User is blocked", 403)

    if not created:
        updated = _sync_telegram_profile(
            user,
            first_name=first_name,
            last_name=last_name,
            telegram_username=telegram_username,
            locale=locale,
            timezone_name=timezone_name,
        )
        if updated:
            user.save(update_fields=updated)

    attach_referral_if_needed(user, (payload.referral_code or "").strip())
    ensure_referral_code(user)
    access = create_access_token(user_id=user.id, telegram_id=user.telegram_id)
    refresh = create_refresh_token(user_id=user.id)
    response = JsonResponse({"client_message": "Authentication successful", "user": _user_payload(user)})
    set_auth_cookies(response, access=access, refresh=refresh)
    return response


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
    if not user or user.is_blocked:
        raise ClientError("AUTH_REQUIRED", "Authentication required", 401)
    access = create_access_token(user_id=user.id, telegram_id=user.telegram_id)
    refresh = create_refresh_token(user_id=user.id)
    response = JsonResponse({"client_message": "Session refreshed", "user": _user_payload(user)})
    set_auth_cookies(response, access=access, refresh=refresh)
    return response


@router.post("/auth/logout")
def auth_logout(request):
    response = JsonResponse({"client_message": "Logged out"})
    clear_auth_cookies(response)
    return response


@router.get("/internal/bot-config")
def internal_bot_config(request):
    _require_internal(request)
    cfg = get_or_create_app_config()
    return _no_store_json(
        {
            "bot_enabled": cfg.bot_enabled,
            "bot_token": cfg.bot_token,
            "bot_username": cfg.bot_username,
            "webapp_url": settings.PUBLIC_ORIGIN,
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

    user, created = User.objects.get_or_create(
        telegram_id=telegram_id,
        defaults={
            "username": f"tg_{telegram_id}",
            "telegram_first_name": (payload.first_name or "")[:150],
            "telegram_last_name": (payload.last_name or "")[:150],
            "telegram_username": _normalize_telegram_username(payload.telegram_username),
            "locale": locale,
            "timezone": timezone_name or "UTC",
            "preferred_currency": preferred_currency,
        },
    )
    updated = _sync_telegram_profile(
        user,
        first_name=payload.first_name,
        last_name=payload.last_name,
        telegram_username=payload.telegram_username,
        locale=locale,
        timezone_name=timezone_name,
    )
    if updated:
        user.save(update_fields=updated)

    attach_referral_if_needed(user, (payload.referral_code or "").strip())
    ensure_referral_code(user)

    from .ops_alerts import bind_ops_alert_recipient

    bind_ops_alert_recipient(
        telegram_id=telegram_id,
        telegram_username=user.telegram_username or payload.telegram_username,
    )

    return _no_store_json(
        {
            "created": created,
            "locale": user.locale,
            "timezone": user.timezone,
            "telegram_first_name": user.telegram_first_name,
            "telegram_last_name": user.telegram_last_name,
            "telegram_username": user.telegram_username,
        }
    )


@router.get("/public/config")
def public_config(request):
    from .fx import get_usd_rub_rate, get_usd_uzs_rate
    from .payment_methods import list_payment_methods
    from .readiness import evaluate_readiness

    cfg = get_or_create_app_config()
    report = evaluate_readiness()
    system_ready = bool(report.get("ready"))
    # Frontend treats this as the single maintenance switch (admin OR not ready).
    maintenance = bool(cfg.maintenance_mode) or (not system_ready)
    usd_uzs = get_usd_uzs_rate(cfg.usd_uzs_rate)
    usd_rub = get_usd_rub_rate(cfg.usd_rub_rate)
    return {
        "maintenance_mode": maintenance,
        "ready": system_ready,
        "support_url": cfg.support_url or None,
        "community_url": cfg.community_url or None,
        "bot_username": cfg.bot_username or None,
        "referral_enabled": bool(cfg.referral_enabled),
        "reward_withdraw_enabled": bool(cfg.reward_withdraw_enabled),
        "usd_uzs_rate": str(usd_uzs),
        "usd_rub_rate": str(usd_rub),
        "payment_methods": list_payment_methods(),
    }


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
    return _user_payload(user)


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
    if payload.timezone:
        tz = payload.timezone.strip()[:64]
        if tz and tz != user.timezone:
            user.timezone = tz
            updated.append("timezone")
    if updated:
        user.save(update_fields=updated)
    return _user_payload(user)


@router.get("/assets")
def list_assets(request):
    _require_user(request)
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
    _require_user(request)
    return {"items": list_stars_packages()}


def _media_url(asset) -> str:
    if not asset:
        return ""
    return (getattr(asset, "url", None) or "").strip()


def _serialize_gift(gift: TelegramGift, *, locale: str = "en") -> dict[str, Any]:
    from .gift_media_proxy import gift_public_media_urls

    media = gift_public_media_urls(gift)
    # Prefer live Telegram proxy; fall back to legacy MediaAsset revision if present.
    rev = gift.media_revision
    preview = media["preview_url"] or _media_url(rev.preview if rev else None) or _media_url(
        rev.thumb if rev else None
    )
    thumb = media["thumb_url"] or _media_url(rev.thumb if rev else None) or preview
    animated = media["animated_url"] or _media_url(rev.animated if rev else None)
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
    user = _require_user(request)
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
    user = _require_user(request)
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
    margin = buy_margin_for_product(cfg, PRODUCT_NFT)
    sub_pct, _ = subscription_discount_for_user(user)
    for payload in payloads:
        stars = int(payload.get("stars_price") or 0)
        if stars <= 0:
            continue
        usdt_cost = stars_usdt_cost_linear(stars)
        usdt_full = apply_buy_margin(usdt_cost, margin)
        usdt_charged = apply_subscription_discount(
            usdt_charged=usdt_full,
            usdt_cost_floor=usdt_cost,
            discount_percent=sub_pct,
        )
        fiat_before = usdt_to_fiat(usdt_full, "UZS", cfg)
        fiat_amount = usdt_to_fiat(usdt_charged, "UZS", cfg)
        payload["amount_fiat"] = str(fiat_amount)
        payload["fiat_currency"] = "UZS"
        if sub_pct > 0:
            payload["amount_fiat_before_discount"] = str(fiat_before)
            payload["subscription_discount_percent"] = str(sub_pct)


def _nft_collection_group_key(row: dict[str, Any]) -> str:
    gid = row.get("base_gift_id")
    if gid is not None and str(gid).strip() != "":
        return f"id:{gid}"
    name = (row.get("collection_name") or row.get("title") or "").strip().lower()
    return f"name:{name}" if name else "other"


def _mix_nft_rows_round_robin(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Interleave collections for browse (cheap-first within each group)."""
    return _mix_nft_rows_seeded(rows, seed=None)


def _mix_nft_rows_seeded(rows: list[dict[str, Any]], *, seed: int | None) -> list[dict[str, Any]]:
    """Round-robin mix; optional seed shuffles collection order (per-user diversity)."""
    import random
    from collections import OrderedDict, deque

    buckets: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
    for row in rows:
        key = _nft_collection_group_key(row)
        buckets.setdefault(key, []).append(row)

    keys = list(buckets.keys())
    if seed is not None and len(keys) > 1:
        rng = random.Random(int(seed) & 0xFFFFFFFF)
        rng.shuffle(keys)

    queues: list[deque[dict[str, Any]]] = []
    for key in keys:
        items = buckets[key]
        items.sort(key=lambda r: (int(r.get("stars_price") or 0), str(r.get("slug") or "")))
        queues.append(deque(items))

    mixed: list[dict[str, Any]] = []
    while queues:
        nxt: list[deque[dict[str, Any]]] = []
        for q in queues:
            if not q:
                continue
            mixed.append(q.popleft())
            if q:
                nxt.append(q)
        queues = nxt
    return mixed


# Sticky per-user mix order so remount / pagination stays consistent for hours.
NFT_MIX_SESSION_TTL = 3 * 3600


def _stable_mix_nft_rows_for_user(rows: list[dict[str, Any]], *, user_id: int) -> list[dict[str, Any]]:
    """Keep each user's mix slug order for NFT_MIX_SESSION_TTL; append new listings only."""
    from django.core.cache import cache

    by_slug: dict[str, dict[str, Any]] = {}
    for row in rows:
        slug = str(row.get("slug") or "").strip()
        if slug:
            by_slug[slug] = row

    cache_key = f"nft_user_mix_v1:{int(user_id)}"
    packed = cache.get(cache_key)
    if isinstance(packed, dict) and isinstance(packed.get("slugs"), list):
        slugs = [str(s) for s in packed["slugs"] if str(s or "").strip()]
        seed = int(packed.get("seed") or user_id)
        ordered = [by_slug[s] for s in slugs if s in by_slug]
        seen = set(slugs)
        leftovers = [row for slug, row in by_slug.items() if slug not in seen]
        if leftovers:
            ordered.extend(_mix_nft_rows_seeded(leftovers, seed=seed ^ 0x9E3779B9))
            cache.set(
                cache_key,
                {"slugs": [str(r.get("slug") or "") for r in ordered], "seed": seed},
                timeout=NFT_MIX_SESSION_TTL,
            )
        return ordered

    seed = (int(user_id) * 2654435761) & 0xFFFFFFFF
    mixed = _mix_nft_rows_seeded(list(by_slug.values()) or rows, seed=seed)
    cache.set(
        cache_key,
        {"slugs": [str(r.get("slug") or "") for r in mixed], "seed": seed},
        timeout=NFT_MIX_SESSION_TTL,
    )
    return mixed


def _load_live_nft_catalog() -> list[dict[str, Any]]:
    from .telethon_nft import fetch_live_resale_catalog, resolve_nft_gift_ids_for_catalog

    cfg = get_or_create_app_config()
    gift_ids = resolve_nft_gift_ids_for_catalog(cfg)
    if not gift_ids:
        return []
    # Browse is cache-only — Celery sync_collectible_nfts refreshes Redis.
    return fetch_live_resale_catalog(gift_ids, use_cache=True, allow_refresh=False)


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
    """Browse Collectible Gift resales from Redis catalog (Celery-warmed)."""
    user = _require_user(request)
    page = max(int(page or 1), 1)
    page_size = min(clamp_page_size(page_size or 12), 48)
    cfg = get_or_create_app_config()
    purchase_ok = nft_purchase_available(config=cfg)

    empty = {
        "page": page,
        "page_size": page_size,
        "total": 0,
        "items": [],
        "collections": [],
        "facets": {"collections": [], "models": [], "backdrops": [], "symbols": []},
        "purchase_available": False,
        "expanding": False,
    }

    if not getattr(cfg, "nft_catalog_enabled", True):
        return empty

    try:
        rows = list(_load_live_nft_catalog())
    except ClientError as exc:
        if exc.code in {"GIFT_ACCOUNT_NOT_READY", "GIFT_ACCOUNT_UNAUTHORIZED"}:
            return empty
        raise

    from .telethon_nft import (
        get_search_overlay_rows,
        maybe_enqueue_nft_search_expand,
        row_search_score,
        _stamp_first_seen,
    )

    def _csv_values(raw: str) -> list[str]:
        return [part.strip().lower() for part in (raw or "").split(",") if part.strip()]

    query = (q or "").strip()
    coll_set = set(_csv_values(collection))
    model_set = set(_csv_values(model))
    backdrop_set = set(_csv_values(backdrop))
    symbol_set = set(_csv_values(symbol))

    # Facets from the full cached catalog (before filters) so pickers stay stable.
    collections_map: dict[str, str] = {}
    models: set[str] = set()
    backdrops: set[str] = set()
    symbols: set[str] = set()
    for r in rows:
        key = str(r.get("base_gift_id") or r.get("collection_name") or "")
        if key and key not in collections_map:
            collections_map[key] = r.get("collection_name") or key
        m = (r.get("model") or "").strip()
        b = (r.get("backdrop") or "").strip()
        s = (r.get("symbol") or "").strip()
        if m:
            models.add(m)
        if b:
            backdrops.add(b)
        if s:
            symbols.add(s)

    if query:
        # Soft background expand when the warm catalog is thin for this query.
        overlay = get_search_overlay_rows(query)
        if overlay:
            seen = {str(r.get("slug") or "") for r in rows}
            for item in overlay:
                slug = str(item.get("slug") or "")
                if slug and slug not in seen:
                    rows.append(item)
                    seen.add(slug)

    if query:
        scored: list[tuple[float, dict]] = []
        for r in rows:
            score = row_search_score(r, query)
            if score > 0:
                scored.append((score, r))
        # Keep score for recommended ranking when sort=mix.
        rows = [r for _, r in scored]
        score_by_slug = {str(r.get("slug") or ""): sc for sc, r in scored}
    else:
        score_by_slug = {}

    if coll_set:
        rows = [
            r
            for r in rows
            if (r.get("collection_name") or "").lower() in coll_set
            or str(r.get("base_gift_id") or "") in coll_set
        ]
    if model_set:
        rows = [r for r in rows if (r.get("model") or "").strip().lower() in model_set]
    if backdrop_set:
        rows = [r for r in rows if (r.get("backdrop") or "").strip().lower() in backdrop_set]
    if symbol_set:
        rows = [r for r in rows if (r.get("symbol") or "").strip().lower() in symbol_set]

    # Ensure first_seen for newest/oldest without blocking on missing keys.
    try:
        _stamp_first_seen(rows)
    except Exception:  # noqa: BLE001
        pass

    def _num_key(r: dict) -> int:
        return int(r.get("num") or r.get("display_number") or r.get("index") or 0)

    def _seen_key(r: dict) -> float:
        raw = r.get("first_seen_at")
        if isinstance(raw, (int, float)):
            return float(raw)
        # Fallback: higher edition numbers tend to be newer mints.
        return float(_num_key(r))

    sort_key = (sort or "mix").strip().lower()
    if sort_key == "price_desc":
        rows.sort(key=lambda r: int(r.get("stars_price") or 0), reverse=True)
    elif sort_key == "price_asc":
        rows.sort(key=lambda r: int(r.get("stars_price") or 0))
    elif sort_key == "newest":
        rows.sort(key=_seen_key, reverse=True)
    elif sort_key == "oldest":
        rows.sort(key=_seen_key)
    elif sort_key == "num_asc":
        rows.sort(key=_num_key)
    elif sort_key == "num_desc":
        rows.sort(key=_num_key, reverse=True)
    elif sort_key == "mix" and query:
        # Google-like: relevance first, then cheaper as a soft tie-break.
        rows.sort(
            key=lambda r: (
                -(score_by_slug.get(str(r.get("slug") or ""), 0.0)),
                int(r.get("stars_price") or 0),
            )
        )
    elif sort_key == "mix":
        rows = _stable_mix_nft_rows_for_user(rows, user_id=int(getattr(user, "id", 0) or 0))
    else:
        rows.sort(key=lambda r: int(r.get("stars_price") or 0))

    total = len(rows)
    expanding = False
    if query and not (model_set or backdrop_set or symbol_set or coll_set):
        expanding = maybe_enqueue_nft_search_expand(query=query, hit_count=total)

    start = (page - 1) * page_size
    page_rows = [dict(r) for r in rows[start : start + page_size]]
    for item in page_rows:
        item["purchase_available"] = purchase_ok
    _attach_nft_prices(page_rows, user=user)

    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": page_rows,
        "collections": [{"address": addr, "name": name} for addr, name in collections_map.items()],
        "facets": {
            "collections": [{"address": addr, "name": name} for addr, name in collections_map.items()],
            "models": sorted(models, key=str.lower)[:80],
            "backdrops": sorted(backdrops, key=str.lower)[:80],
            "symbols": sorted(symbols, key=str.lower)[:80],
        },
        "purchase_available": purchase_ok,
        "expanding": expanding,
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
    try:
        # Short per-attempt timeout: Fragment sometimes hangs on a variant.
        with httpx.Client(timeout=httpx.Timeout(8.0, connect=4.0), follow_redirects=True, headers=headers) as client:
            for url in urls:
                try:
                    upstream = client.get(url)
                except Exception:  # noqa: BLE001
                    continue
                last_status = int(upstream.status_code)
                if upstream.status_code != 200 or not upstream.content:
                    continue
                content = bytes(upstream.content)
                content_type = (upstream.headers.get("content-type") or default_type).split(";")[0].strip()
                break
    except Exception as exc:  # noqa: BLE001
        raise ClientError("NFT_UNAVAILABLE", "NFT media unavailable", 502) from exc

    if not content:
        # Brief negative cache so a flaky CDN miss does not stampede.
        cache.set(miss_key, "1", timeout=30)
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
    user = _require_user(request)
    cfg = get_or_create_app_config()
    if not getattr(cfg, "nft_catalog_enabled", True):
        raise ClientError("NFT_UNAVAILABLE", "NFT catalog is disabled", 404)

    from .telethon_nft import fetch_live_nft_by_slug

    key = str(slug or "").strip()
    try:
        item = fetch_live_nft_by_slug(key, allow_refresh=False)
    except ClientError as exc:
        if exc.code in {"GIFT_ACCOUNT_NOT_READY", "GIFT_ACCOUNT_UNAUTHORIZED"}:
            raise ClientError("NFT_UNAVAILABLE", "NFT catalog is temporarily unavailable", 503) from exc
        raise
    if not item or int(item.get("stars_price") or 0) <= 0:
        raise ClientError("NFT_UNAVAILABLE", "NFT not found", 404)
    out = dict(item)
    out["purchase_available"] = nft_purchase_available(config=cfg)
    _attach_nft_prices([out], user=user)
    return out


@router.post("/recipients/validate")
def recipients_validate(request, payload: ValidateRecipientIn):
    _require_user(request, mutation=True)
    from django.core.cache import cache

    asset = (payload.asset or "STARS").strip().upper() or "STARS"
    handle = (payload.username or "").strip().lstrip("@").lower()
    months = int(payload.months or 3) if asset == "PREMIUM" else 0
    cache_key = f"recipient_validate_v2:{asset}:{handle}:{months}"
    cached = cache.get(cache_key)
    if isinstance(cached, dict) and cached.get("ok"):
        return cached

    if asset == "PREMIUM":
        info = lookup_premium_recipient(payload.username, months=months or 3)
    elif asset in {"GIFTS", "NFT"}:
        from .telethon_gifts import resolve_gift_recipient

        info = resolve_gift_recipient(payload.username)
    else:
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
    user = _require_user(request, mutation=True)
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
    )
    return serialize_order(order)


@router.get("/orders")
def orders_list(request, page: int = 1, page_size: int = 20, status: str = ""):
    user = _require_user(request)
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
    return serialize_order(order)


@router.post("/orders/{order_id}/pay/mock")
def orders_pay_mock(request, order_id: str, payload: MockPayIn):
    """Dev-only. Production uses HUMO Telegram scrape → confirm_card_payment_match."""
    user = _require_user(request, mutation=True)
    order = mock_pay_order(user=user, order_id=order_id, idempotency_key=payload.idempotency_key)
    from .tasks import fulfill_buy_order

    fulfill_buy_order.delay(str(order.id))
    order.refresh_from_db()
    return serialize_order(order)


@router.post("/orders/{order_id}/checkout")
def orders_checkout(request, order_id: str, payload: CheckoutIn):
    """Start external checkout (Click / Payme / Whop / Prime). P2P uses the card pay page."""
    from .checkout import start_checkout

    user = _require_user(request, mutation=True)
    return start_checkout(user=user, method=payload.method, order_id=order_id)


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


@router.get("/leaderboards")
def leaderboards(request):
    """Top buyers by spend for the viewer’s local calendar day / week / month."""
    user = _require_user(request)
    from .leaderboards import build_leaderboards

    return build_leaderboards(viewer=user)


@router.get("/referral/invitees")
def referral_invitees(request, page: int = 1, page_size: int = 20):
    user = _require_user(request)
    from .rewards import referral_invitees as list_invitees

    page = max(int(page or 1), 1)
    page_size = clamp_page_size(page_size)
    return list_invitees(user=user, page=page, page_size=page_size)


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
    return {
        "asset_symbol": REWARD_ASSET,
        "available": str(bal.available),
        "lifetime_earned": str(bal.lifetime_earned),
        "lifetime_withdrawn": str(bal.lifetime_withdrawn),
        "withdraw_enabled": bool(cfg.reward_withdraw_enabled),
        "withdraw_min": str(effective_reward_withdraw_min()),
        "withdraw_max": str(effective_reward_withdraw_max()),
    }


@router.get("/rewards/ledger")
def rewards_ledger(request, page: int = 1, page_size: int = 20):
    user = _require_user(request)
    from .models import RewardLedgerEntry

    page = max(int(page or 1), 1)
    page_size = clamp_page_size(page_size)
    qs = RewardLedgerEntry.objects.filter(user=user)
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


@router.post("/rewards/withdraw")
def rewards_withdraw(request, payload: RewardWithdrawIn):
    user = _require_user(request, mutation=True)
    from .rewards import create_reward_withdraw, serialize_crypto_operation
    from .tasks import execute_crypto_operation_task

    amount = _parse_decimal(payload.amount, "amount")
    if amount is None:
        raise ClientError("INVALID_AMOUNT", "Invalid amount", 400)
    op = create_reward_withdraw(
        user=user,
        amount=amount,
        destination_address=payload.destination_address,
        idempotency_key=payload.idempotency_key or "",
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


@router.get("/subscriptions/plans")
def subscriptions_plans(request):
    _require_user(request)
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
        serialize_subscription_order,
        serialize_subscription_plan,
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
                "plan": serialize_subscription_plan(active.plan),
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
    from .subscriptions import create_subscription_order, serialize_subscription_order

    order = create_subscription_order(
        user=user,
        plan_code=payload.plan_code,
        idempotency_key=payload.idempotency_key,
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

    user = _require_user(request, mutation=True)
    return start_checkout(user=user, method=payload.method, subscription_order_id=order_id)


@router.post("/webhooks/inpay/")
def webhook_inpay(request):
    """inPAY payment.success callback — signature + amount verified."""
    import json

    from .checkout import confirm_provider_payment
    from .models import Payment
    from .providers import inpay

    raw = request.body.decode("utf-8") if request.body else ""
    sig = request.headers.get("X-InPAY-Signature", "")
    if not inpay.verify_webhook_signature(raw, sig):
        raise ClientError("FORBIDDEN", "Invalid signature", 401)
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError as exc:
        raise ClientError("INVALID_REQUEST", "Invalid JSON", 400) from exc

    payload = data.get("data") if isinstance(data.get("data"), dict) else data
    status = str(payload.get("status") or data.get("status") or "").lower()
    if status not in {"success", "paid", "succeeded"} and not payload.get("is_paid"):
        return {"ok": True}

    our_id = str(payload.get("order_id") or payload.get("merchant_order_id") or "")
    provider_ref = str(payload.get("id") or payload.get("transaction_id") or our_id)
    paid_amount = payload.get("amount")
    if paid_amount is None:
        paid_amount = payload.get("sum") or payload.get("paid_amount")

    payment = None
    if our_id:
        try:
            payment = Payment.objects.filter(id=our_id).first()
        except (ValueError, TypeError):
            payment = None
    if not payment and provider_ref:
        payment = (
            Payment.objects.filter(
                provider__in=[Payment.PROVIDER_INPAY_CLICK, Payment.PROVIDER_INPAY_PAYME],
                provider_ref=provider_ref,
                status=Payment.STATUS_PENDING,
            )
            .order_by("-created_at")
            .first()
        )
    if not payment:
        return {"ok": True}

    if paid_amount is None:
        raise ClientError("INVALID_REQUEST", "Missing paid amount", 400)

    confirm_provider_payment(
        payment=payment,
        provider_ref=provider_ref or str(payment.id),
        metadata={"inpay": payload},
        expected_amount=paid_amount,
        expected_currency="UZS",
        allowed_providers={Payment.PROVIDER_INPAY_CLICK, Payment.PROVIDER_INPAY_PAYME},
    )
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
    written = enqueue_analytics_events(
        user_id=user.id if user is not None else None,
        events=payload.events or [],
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


@api.exception_handler(ClientError)
def client_error_handler(request, exc: ClientError):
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
