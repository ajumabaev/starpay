"""Admin view: who is online in the Mini App right now."""

from __future__ import annotations

from datetime import datetime, timezone as dt_timezone

from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from django.db.models import Max

from apps.core.models import AnalyticsEvent, User
from apps.core.presence import PRESENCE_TTL_SECONDS, list_online


def user_admin_label(user: User | None, *, user_id: int) -> str:
    if not user:
        return f"#{user_id}"
    if user.telegram_first_name:
        full = f"{user.telegram_first_name} {user.telegram_last_name or ''}".strip()
        if full:
            return full
    if user.telegram_username:
        return (user.telegram_username or "").strip().lstrip("@")
    return (user.username or "").strip() or f"#{user.pk}"


def build_visitors_today_items(*, day_start, limit: int = 150) -> list[dict]:
    """Unique Mini App users with analytics since ``day_start`` (dashboard visitors table)."""
    rows = list(
        AnalyticsEvent.objects.filter(created_at__gte=day_start, user_id__isnull=False)
        .values("user_id")
        .annotate(last_seen=Max("created_at"))
        .order_by("-last_seen")[: max(1, int(limit))]
    )
    if not rows:
        return []
    user_ids = [int(r["user_id"]) for r in rows]
    users_by_id = {
        u.pk: u
        for u in User.objects.filter(pk__in=user_ids).only(
            "id",
            "username",
            "telegram_username",
            "telegram_first_name",
            "telegram_last_name",
        )
    }
    items: list[dict] = []
    for row in rows:
        uid = int(row["user_id"])
        user = users_by_id.get(uid)
        change_url = reverse("admin:core_user_change", args=[uid]) if user else ""
        items.append(
            {
                "user_id": uid,
                "label": user_admin_label(user, user_id=uid),
                "last_seen": row.get("last_seen"),
                "change_url": change_url,
            }
        )
    return items


def build_online_users_items(*, limit: int = 300) -> list[dict]:
    """Rows for the online-users table (dashboard metrics + standalone admin page)."""
    rows = list_online(limit=limit)
    users_by_id = {
        u.pk: u
        for u in User.objects.filter(pk__in=[r["user_id"] for r in rows]).only(
            "id",
            "username",
            "telegram_id",
            "telegram_username",
            "telegram_first_name",
            "telegram_last_name",
            "last_login",
            "date_joined",
        )
    }
    items: list[dict] = []
    for row in rows:
        user = users_by_id.get(row["user_id"])
        last_seen = None
        if row.get("last_seen_ts"):
            last_seen = datetime.fromtimestamp(float(row["last_seen_ts"]), tz=dt_timezone.utc)
        change_url = reverse("admin:core_user_change", args=[row["user_id"]]) if user else ""
        label = user_admin_label(user, user_id=int(row["user_id"]))
        items.append(
            {
                "user_id": row["user_id"],
                "label": label,
                "telegram_id": getattr(user, "telegram_id", None),
                "source": row.get("source") or "—",
                "last_seen": last_seen,
                "change_url": change_url,
            }
        )
    return items


@staff_member_required
def online_users_view(request):
    items = build_online_users_items()
    context = {
        **admin_site_each_context(request),
        "title": _("Online users"),
        "online_items": items,
        "online_count": len(items),
        "presence_ttl": PRESENCE_TTL_SECONDS,
        "generated_at": timezone.now(),
        "refresh_seconds": 15,
    }
    return render(request, "admin/core/online_users.html", context)


def admin_site_each_context(request) -> dict:
    from apps.core.admin_site import admin_site

    return admin_site.each_context(request)
