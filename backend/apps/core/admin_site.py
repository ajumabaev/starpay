from django.http import HttpResponseBadRequest, JsonResponse
from django.urls import path
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST
from django.views.i18n import set_language
from unfold.sites import UnfoldAdminSite

from apps.core.utils_timezone import SESSION_TIMEZONE_KEY, is_valid_iana_timezone


class StarPayAdminSite(UnfoldAdminSite):
    site_header = _("StarPay")
    site_title = _("StarPay")
    index_title = _("Dashboard")
    index_template = "admin/dashboard.html"

    def admin_view(self, view, cacheable=False):
        from functools import wraps

        from apps.core.risk.events import risk_event_actor

        @wraps(view)
        def with_actor(request, *args, **kwargs):
            with risk_event_actor(getattr(request, "user", None)):
                return view(request, *args, **kwargs)

        return super().admin_view(with_actor, cacheable)

    def get_urls(self):
        return [
            path("i18n/setlang/", set_language, name="set_language"),
            path("set-timezone/", self.admin_view(set_timezone_view), name="set_timezone"),
            path(
                "online-users/",
                self.admin_view(online_users_admin_view),
                name="online_users",
            ),
        ] + super().get_urls()


def online_users_admin_view(request):
    from apps.core.admin_online import online_users_view

    return online_users_view(request)


@require_POST
def set_timezone_view(request):
    """Persist browser timezone into session + staff profile (admin displays local time)."""
    import json

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return HttpResponseBadRequest("invalid json")

    tz_name = (payload.get("timezone") or "").strip()
    if not is_valid_iana_timezone(tz_name):
        return HttpResponseBadRequest("invalid timezone")

    session_changed = (request.session.get(SESSION_TIMEZONE_KEY) or "").strip() != tz_name
    if session_changed:
        request.session[SESSION_TIMEZONE_KEY] = tz_name

    updated = False
    user = request.user
    if getattr(user, "is_authenticated", False) and getattr(user, "is_staff", False):
        if (getattr(user, "timezone", None) or "").strip() != tz_name:
            user.timezone = tz_name
            user.save(update_fields=["timezone"])
            updated = True

    return JsonResponse(
        {
            "ok": True,
            "timezone": tz_name,
            "updated": updated,
            "session_changed": session_changed,
        }
    )

admin_site = StarPayAdminSite(name="admin")
