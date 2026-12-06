"""Unfold admin dashboard callbacks for starpay."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from django.db.models import Count, Sum
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.formats import number_format
from django.utils.translation import gettext_lazy as _

from apps.core.bot_docker import status as bot_container_status
from apps.core.models import Account, AppConfigSingleton, BuyOrder, PaymentCard, User, Wallet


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


def _fmt_money(value, *, currency: str = "USDT", places: int = 2) -> str:
    """Compact money for metric cards: ``1.81 USDT`` (no 18dp noise)."""
    quant = Decimal("1").scaleb(-places)
    amount = Decimal(value or 0).quantize(quant, rounding=ROUND_HALF_UP)
    return f"{_fmt(amount)} {currency}"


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
                "title": _("Analytics events"),
                "icon": "monitoring",
                "link": _admin_link("core", "analyticsevent"),
            },
            {
                "title": _("Treasury ledger"),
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
                "title": _("Frozen orders"),
                "icon": "ac_unit",
                "link": _admin_link("core", "buyorder", query="?status__exact=frozen"),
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
                "title": _("Risk profiles"),
                "icon": "health_and_safety",
                "link": _admin_link("core", "userriskprofile"),
            },
            {
                "title": _("Reward journal"),
                "icon": "menu_book",
                "link": _admin_link("core", "rewardledgerentry"),
            },
            {
                "title": _("Reward balances"),
                "icon": "account_balance_wallet",
                "link": _admin_link("core", "rewardbalance"),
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
                "title": _("Account"),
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
                "title": _("Spend gift tiers"),
                "icon": "featured_seasonal_and_gifts",
                "link": _admin_link("core", "spendgifttier"),
            },
            {
                "title": _("Subscription plans"),
                "icon": "workspace_premium",
                "link": _admin_link("core", "subscriptionplan"),
            },
            {
                "title": _("Tasks"),
                "icon": "task_alt",
                "link": _admin_link("core", "taskdefinition"),
            },
            {
                "title": _("Prize leaderboard slots"),
                "icon": "emoji_events",
                "link": _admin_link("core", "prizeslotconfig"),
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
        ]
    )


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
    cache_key = f"admin:dashboard:metric_cards:v4:{tz_name}"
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
    revenue_today = (
        BuyOrder.objects.filter(
            status=BuyOrder.STATUS_COMPLETED,
            completed_at__gte=day_start,
        ).aggregate(v=Sum("amount_usdt_charged"))["v"]
        or 0
    )
    in_progress = BuyOrder.objects.exclude(status__in=_ORDER_TERMINAL_STATUSES).count()

    cards = [
        {"label": str(_("Total users")), "value": _fmt(users_total)},
        {"label": str(_("Visitors today")), "value": _fmt(visitors_today)},
        {"label": str(_("Total orders")), "value": _fmt(orders_today)},
        {"label": str(_("Completed orders")), "value": _fmt(completed_today)},
        {"label": str(_("Revenue")), "value": _fmt_money(revenue_today, currency="USDT")},
        {"label": str(_("In progress")), "value": _fmt(in_progress)},
        {
            "label": str(_("Bot")),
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


def dashboard_callback(request, context: dict[str, Any]) -> dict[str, Any]:
    # StaffTimezoneMiddleware already activated the admin's local TZ for this request.
    from apps.core.admin_online import build_online_users_items

    online_items = build_online_users_items()
    context.update(
        {
            "dashboard_metric_cards": _metric_cards(tz=timezone.get_current_timezone()),
            "dashboard_online_users": online_items,
            "dashboard_online_count": len(online_items),
            "dashboard_acquisition_sources": acquisition_source_stats(),
            "dashboard_monitoring_apps": build_monitoring_apps(),
            "dashboard_config_apps": build_config_apps(),
            "dashboard_settings_link": build_settings_link(),
        }
    )
    return context
