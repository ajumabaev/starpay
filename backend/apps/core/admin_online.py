"""Admin view: who is online in the Mini App right now."""

from __future__ import annotations

from datetime import datetime, timezone as dt_timezone

from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core.models import User
from apps.core.presence import PRESENCE_TTL_SECONDS, list_online


@staff_member_required
def online_users_view(request):
    rows = list_online(limit=300)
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
    items = []
    for row in rows:
        user = users_by_id.get(row["user_id"])
        last_seen = None
        if row.get("last_seen_ts"):
            last_seen = datetime.fromtimestamp(float(row["last_seen_ts"]), tz=dt_timezone.utc)
        change_url = reverse("admin:core_user_change", args=[row["user_id"]]) if user else ""
        label = f"#{row['user_id']}"
        if user:
            if user.telegram_username:
                label = f"@{user.telegram_username} (#{user.pk})"
            elif user.telegram_first_name:
                label = f"{user.telegram_first_name} (#{user.pk})"
            else:
                label = f"{user.username} (#{user.pk})"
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
