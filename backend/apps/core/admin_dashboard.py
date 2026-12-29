"""Unfold admin dashboard callbacks for starpay."""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from django.db.models import Count
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.formats import number_format
from django.utils.translation import gettext_lazy as _

from apps.core.bot_docker import status as bot_container_status
from apps.core.decimal_fmt import format_uzs_spaced
from apps.core.models import Account, AppConfigSingleton, BuyOrder, PaymentCard, User, Wallet
from apps.core.services import FIAT_DECIMALS


def _admin_link(app_label: str, model_name: str, *, query: str = "") -> str | None:
    try:
        return f"{reverse(f'admin:{app_label}_{model_name}_changelist')}{query}"
    except NoReverseMatch:
        return None


def _singleton_link(model, *, add_name: str, change_name: str) -> str | None:
    obj = model.objects.order_by("pk").only("pk").first()
    try:
        if obj is None:
            return reverse(add_name)
        return reverse(change_name, args=[obj.pk])
    except NoReverseMatch:
        return None


def _launcher(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"title": str(entry["title"]), "icon": entry["icon"], "link": entry["link"]}
        for entry in entries
        if entry.get("link")
    ]


def _fmt(value) -> str:
    try:
        return number_format(value, force_grouping=True, use_l10n=True)
    except Exception:
        return str(value)


def _fmt_uzs_sum(value) -> str:
    """Dashboard UZS: ``11 000 сум`` / ``11 000.1 сум`` (matches admin order lists)."""
    return f"{format_uzs_spaced(value)} {_('sum')}"


def _pricing_dict(stonfi_raw: Any) -> dict[str, Any]:
    if not isinstance(stonfi_raw, dict):
        return {}
    pricing = stonfi_raw.get("pricing")
    return pricing if isinstance(pricing, dict) else {}


def _decimal_field(raw: Any) -> Decimal | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        return Decimal(text)
    except (InvalidOperation, ValueError, TypeError):
        return None


def order_fiat_margin_uzs(
    *,
    amount_fiat: Any,
    amount_usdt_cost: Any,
    stonfi_raw: Any,
    fiat_currency: str = "UZS",
) -> Decimal:
    """Per-order gross profit in UZS (quote snapshot, same rules as ``build_quote``)."""
    if (fiat_currency or "UZS").strip().upper() != "UZS":
        return Decimal("0")
    fiat = _decimal_field(amount_fiat) or Decimal("0")
    pricing = _pricing_dict(stonfi_raw)

    margin = _decimal_field(pricing.get("amount_fiat_margin"))
    if margin is not None:
        margin = margin.quantize(FIAT_DECIMALS, rounding=ROUND_HALF_UP)
        return margin if margin > 0 else Decimal("0")

    cost = _decimal_field(pricing.get("amount_fiat_cost"))
    if cost is None and amount_usdt_cost is not None:
        rate = _decimal_field(pricing.get("usd_uzs_rate"))
        usdt = _decimal_field(amount_usdt_cost)
        if rate is not None and rate > 0 and usdt is not None:
            cost = (usdt * rate).quantize(FIAT_DECIMALS, rounding=ROUND_CEILING)
    if cost is not None:
        delta = (fiat - cost).quantize(FIAT_DECIMALS, rounding=ROUND_HALF_UP)
        return delta if delta > 0 else Decimal("0")
    return Decimal("0")


def completed_uzs_revenue_and_profit(*, day_start) -> tuple[Decimal, Decimal]:
    """Sum revenue (``amount_fiat``) and profit (pricing margin) for UZS orders completed since ``day_start``."""
    rows = BuyOrder.objects.filter(
        status=BuyOrder.STATUS_COMPLETED,
        completed_at__gte=day_start,
        fiat_currency__iexact="UZS",
    ).values("amount_fiat", "amount_usdt_cost", "stonfi_raw", "fiat_currency")

    revenue = Decimal("0")
    profit = Decimal("0")
    for row in rows:
        fiat = _decimal_field(row.get("amount_fiat")) or Decimal("0")
        revenue += fiat
        profit += order_fiat_margin_uzs(
            amount_fiat=row.get("amount_fiat"),
            amount_usdt_cost=row.get("amount_usdt_cost"),
            stonfi_raw=row.get("stonfi_raw"),
            fiat_currency=str(row.get("fiat_currency") or "UZS"),
        )
    return (
        revenue.quantize(FIAT_DECIMALS, rounding=ROUND_HALF_UP),
        profit.quantize(FIAT_DECIMALS, rounding=ROUND_HALF_UP),
    )


# BuyOrder statuses that finish the order lifecycle (excluded from "In progress").
_ORDER_TERMINAL_STATUSES = (
    BuyOrder.STATUS_COMPLETED,
    BuyOrder.STATUS_FAILED,
    BuyOrder.STATUS_CANCELLED,
    BuyOrder.STATUS_EXPIRED,
)


def build_monitoring_apps() -> list[dict[str, Any]]:
    return _launcher(
        [
            {
                "title": _("Treasury"),
                "icon": "account_balance",
                "link": _admin_link("core", "treasuryledgerentry"),
            },
            {
                "title": _("Withdrawals"),
                "icon": "outbox",
                "link": _admin_link("core", "cryptooperation"),
            },
            {
                "title": _("Spend gift claims"),
                "icon": "redeem",
                "link": _admin_link("core", "spendgiftclaim"),
            },
            {
                "title": _("Prize contest weeks"),
                "icon": "calendar_month",
                "link": _admin_link("core", "prizecontestweek"),
            },
            {
                "title": _("Prize awards"),
                "icon": "military_tech",
                "link": _admin_link("core", "prizeaward"),
            },
            {
                "title": _("Risk history"),
                "icon": "history",
                "link": _admin_link("core", "riskevent", query="?category=restrictions"),
            },
            {
                "title": _("Blocked attempts"),
                "icon": "block",
                "link": _admin_link("core", "riskevent", query="?category=attempts"),
            },
            {
                "title": _("Reward journal"),
                "icon": "menu_book",
                "link": _admin_link("core", "rewardledgerentry"),
            },
            {
                "title": _("Referral accruals"),
                "icon": "group_add",
                "link": _admin_link("core", "referralreward"),
            },
            {
                "title": _("Wallet ledger"),
                "icon": "menu_book",
                "link": _admin_link("core", "walletledgerentry"),
            },
            {
                "title": _("Payments"),
                "icon": "payments",
                "link": _admin_link("core", "payment"),
            },
            {
                "title": _("Login lockouts"),
                "icon": "lock",
                "link": _admin_link("axes", "accessattempt"),
            },
            {
                "title": _("Broadcast runs"),
                "icon": "play_circle",
                "link": _admin_link("core", "broadcastrun"),
            },
            {
                "title": _("Broadcast deliveries"),
                "icon": "send",
                "link": _admin_link("core", "broadcastdelivery"),
            },
            {
                "title": _("System deliveries"),
                "icon": "outgoing_mail",
                "link": _admin_link("core", "systembroadcastdelivery"),
            },
            {
                "title": _("Prize notify log"),
                "icon": "emoji_events",
                "link": _admin_link("core", "prizeleaderboardnotifylog"),
            },
            {
                "title": _("System Telegram texts"),
                "icon": "notifications_active",
                "link": _admin_link(
                    "core",
                    "broadcastmessage",
                    query="?message_kind__exact=system",
                ),
            },
        ]
    )


def build_settings_link() -> str | None:
    return _singleton_link(
        AppConfigSingleton,
        add_name="admin:core_appconfigsingleton_add",
        change_name="admin:core_appconfigsingleton_change",
    )


def build_payment_card_link() -> str | None:
    return _singleton_link(
        PaymentCard,
        add_name="admin:core_paymentcard_add",
        change_name="admin:core_paymentcard_change",
    )


def build_account_link() -> str | None:
    try:
        return reverse("admin:core_account_hub")
    except NoReverseMatch:
        return _admin_link("core", "account")


def build_wallet_link() -> str | None:
    return _singleton_link(
        Wallet,
        add_name="admin:core_wallet_add",
        change_name="admin:core_wallet_change",
    )


def build_config_apps() -> list[dict[str, Any]]:
    return _launcher(
        [
            {
                "title": _("Telegram monitoring"),
                "icon": "manage_accounts",
                "link": build_account_link(),
            },
            {
                "title": _("Wallet"),
                "icon": "account_balance_wallet",
                "link": build_wallet_link(),
            },
            {
                "title": _("Payment card"),
                "icon": "credit_card",
                "link": build_payment_card_link(),
            },
            {
                "title": _("Assets"),
                "icon": "token",
                "link": _admin_link("core", "asset"),
            },
            {
                "title": _("Gifts"),
                "icon": "card_giftcard",
                "link": _admin_link("core", "telegramgift"),
            },
            {
                "title": _("Process gifts"),
                "icon": "featured_seasonal_and_gifts",
                "link": _admin_link("core", "spendgifttier"),
            },
            {
                "title": _("Subscription"),
                "icon": "workspace_premium",
                "link": _admin_link("core", "subscriptionplan"),
            },
            {
                "title": _("Tasks"),
                "icon": "task_alt",
                "link": _admin_link("core", "taskdefinition"),
            },
            {
                "title": _("Giveaways"),
                "icon": "confirmation_number",
                "link": _admin_link("core", "giveaway"),
            },
            {
                "title": _("Prize leaderboard slots"),
                "icon": "emoji_events",
                "link": _admin_link("core", "prizeslotconfig"),
            },
            {
                "title": _("Promo codes"),
                "icon": "sell",
                "link": _admin_link("core", "promocode"),
            },
            {
                "title": _("Shop announcements"),
                "icon": "campaign",
                "link": _shop_announcements_admin_link(),
            },
            {
                "title": _("Broadcast messages"),
                "icon": "forum",
                "link": _admin_link("core", "broadcastmessage"),
            },
            {
                "title": _("Broadcast campaigns"),
                "icon": "campaign",
                "link": _admin_link("core", "broadcastcampaign"),
            },
        ]
    )


def _shop_announcements_admin_link() -> str | None:
    return _admin_link("core", "shopannouncementframe")


def _tz_key(tz) -> str:
    return str(getattr(tz, "key", None) or tz)


def _today_start_local(*, now=None, tz=None):
    """Start of calendar day in the admin's active timezone, as aware UTC."""
    from datetime import timezone as dt_timezone

    aware = now or timezone.now()
    if timezone.is_naive(aware):
        aware = timezone.make_aware(aware, dt_timezone.utc)
    active_tz = tz or timezone.get_current_timezone()
    local = aware.astimezone(active_tz)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(dt_timezone.utc)


def _visitors_today(*, now=None, tz=None) -> int:
    """Unique Mini App users with analytics activity since local midnight for ``tz``."""
    from .models import AnalyticsEvent

    day_start = _today_start_local(now=now, tz=tz)
    return (
        AnalyticsEvent.objects.filter(created_at__gte=day_start, user_id__isnull=False)
        .values("user_id")
        .distinct()
        .count()
    )


def _metric_cards(*, tz=None) -> list[dict[str, Any]]:
    """Dashboard metric cards for the staff member's local calendar day (no help hints).

    Day bounds follow StaffTimezoneMiddleware. Bot / maintenance / in-progress are
    live snapshots; order counts and revenue are since local midnight.
    """
    from django.core.cache import cache

    active_tz = tz or timezone.get_current_timezone()
    tz_name = _tz_key(active_tz)
    cache_key = f"admin:dashboard:metric_cards:v9:{tz_name}"
    cached = cache.get(cache_key)
    if isinstance(cached, list) and cached:
        return cached

    now = timezone.now()
    day_start = _today_start_local(now=now, tz=active_tz)
    cfg = AppConfigSingleton.objects.filter(singleton_key="default").only(
        "bot_token_encrypted", "maintenance_mode"
    ).first()
    bot_st = bot_container_status()

    users_total = User.objects.filter(telegram_id__isnull=False).count()
    visitors_today = _visitors_today(now=now, tz=active_tz)
    orders_today = BuyOrder.objects.filter(created_at__gte=day_start).count()
    completed_today = BuyOrder.objects.filter(
        status=BuyOrder.STATUS_COMPLETED,
        completed_at__gte=day_start,
    ).count()
    revenue_uzs, profit_uzs = completed_uzs_revenue_and_profit(day_start=day_start)
    in_progress = BuyOrder.objects.exclude(status__in=_ORDER_TERMINAL_STATUSES).count()

    cards = [
        {"label": str(_("Total users")), "value": _fmt(users_total)},
        {"label": str(_("Total visitors")), "value": _fmt(visitors_today)},
        {"label": str(_("Total orders")), "value": _fmt(orders_today)},
        {"label": str(_("Completed orders")), "value": _fmt(completed_today)},
        {"label": str(_("Profit")), "value": _fmt_uzs_sum(profit_uzs)},
        {"label": str(_("Revenue")), "value": _fmt_uzs_sum(revenue_uzs)},
        {"label": str(_("In progress")), "value": _fmt(in_progress)},
        {
            "label": str(_("Telegram bot")),
            "value": str(
                _("Running")
                if bot_st.running
                else _("Not created")
                if not bot_st.exists
                else _("Stopped")
            ),
        },
        {
            "label": str(_("Maintenance work")),
            "value": str(_("ON") if (cfg and cfg.maintenance_mode) else _("OFF")),
        },
    ]
    cache.set(cache_key, cards, timeout=30)
    return cards


def acquisition_source_stats(*, limit: int = 20) -> list[dict[str, Any]]:
    """Top acquisition sources among Telegram users (empty → organic / unknown)."""
    rows = (
        User.objects.filter(telegram_id__isnull=False)
        .values("acquisition_source")
        .annotate(count=Count("id"))
        .order_by("-count")[: max(1, int(limit))]
    )
    out: list[dict[str, Any]] = []
    for row in rows:
        src = (row.get("acquisition_source") or "").strip()
        if src:
            link = _admin_link("core", "user", query=f"?acquisition_source__exact={src}")
            label = src
        else:
            link = _admin_link("core", "user", query="?acquisition_source__exact=")
            label = str(_("Organic"))
        out.append(
            {
                "source": src,
                "label": label,
                "count": int(row.get("count") or 0),
                "count_display": _fmt(row.get("count") or 0),
                "link": link,
            }
        )
    return out


def pwa_install_stats(*, limit: int = 20) -> list[dict[str, Any]]:
    """PWA installs by first-touch source. StarPay admin only."""
    rows = (
        User.objects.filter(telegram_id__isnull=False, pwa_installed_at__isnull=False)
        .values("pwa_install_source")
        .annotate(count=Count("id"))
        .order_by("-count")[: max(1, int(limit))]
    )
    out: list[dict[str, Any]] = []
    for row in rows:
        src = (row.get("pwa_install_source") or "").strip()
        if src:
            link = _admin_link("core", "user", query=f"?pwa_install_source__exact={src}")
            label = src
        else:
            link = _admin_link("core", "user", query="?pwa_installed_at__isnull=False&pwa_install_source__exact=")
            label = str(_("Direct"))
        out.append(
            {
                "source": src,
                "label": label,
                "count": int(row.get("count") or 0),
                "count_display": _fmt(row.get("count") or 0),
                "link": link,
            }
        )
    return out


def client_channel_stats() -> list[dict[str, Any]]:
    """Users who have opened each surface. A person can appear in more than one row."""
    base = User.objects.filter(telegram_id__isnull=False)
    rows = (
        ("mini_app", _("Telegram Mini App"), "last_miniapp_at"),
        ("pwa", _("Installed app"), "last_pwa_at"),
        ("browser", _("Browser"), "last_browser_at"),
    )
    out: list[dict[str, Any]] = []
    for channel, label, field in rows:
        count = base.filter(**{f"{field}__isnull": False}).count()
        out.append(
            {
                "channel": channel,
                "label": str(label),
                "count": count,
                "count_display": _fmt(count),
                "link": _admin_link("core", "user", query=f"?last_client_channel__exact={channel}"),
            }
        )
    return out


def dashboard_callback(request, context: dict[str, Any]) -> dict[str, Any]:
    # StaffTimezoneMiddleware already activated the admin's local TZ for this request.
    from apps.core.admin_online import build_online_users_items, build_visitors_today_items

    active_tz = timezone.get_current_timezone()
    now = timezone.now()
    day_start = _today_start_local(now=now, tz=active_tz)
    online_items = build_online_users_items()
    visitors_today = _visitors_today(now=now, tz=active_tz)
    context.update(
        {
            "dashboard_metric_cards": _metric_cards(tz=active_tz),
            "dashboard_online_users": online_items,
            "dashboard_online_count": len(online_items),
            "dashboard_visitors_today": visitors_today,
            "dashboard_visitors_today_display": _fmt(visitors_today),
            "dashboard_visitors_today_users": build_visitors_today_items(day_start=day_start),
            "dashboard_acquisition_sources": acquisition_source_stats(),
            "dashboard_pwa_installs": pwa_install_stats(),
            "dashboard_client_channels": client_channel_stats(),
            "dashboard_monitoring_apps": build_monitoring_apps(),
            "dashboard_config_apps": build_config_apps(),
            "dashboard_settings_link": build_settings_link(),
        }
    )
    return context
