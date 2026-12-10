"""Shop announcement carousel — standalone admin page under Configuration."""

from __future__ import annotations

from django import forms
from django.contrib import messages
from django.http import HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.translation import gettext_lazy as _

from .admin_widgets import ShopAnnouncementMediaField
from .services import get_or_create_app_config
from .shop_announcements import shop_announcement_frame_rows, sync_shop_announcement_frames


class ShopAnnouncementConfigForm(forms.Form):
    shop_announcement_media = ShopAnnouncementMediaField(
        label=_("Slides"),
        required=False,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        cfg = get_or_create_app_config()
        if not self.is_bound:
            self.initial["shop_announcement_media"] = shop_announcement_frame_rows(cfg)


def shop_announcements_admin_urls(model_admin):
    return [
        path(
            "shop-announcements/",
            model_admin.admin_site.admin_view(model_admin.shop_announcements_view),
            name="core_appconfig_shop_announcements",
        ),
    ]


def shop_announcements_view(model_admin, request):
    if not model_admin.has_view_permission(request) or not model_admin.has_change_permission(request):
        from django.core.exceptions import PermissionDenied

        raise PermissionDenied
    cfg = get_or_create_app_config()
    if request.method == "POST":
        form = ShopAnnouncementConfigForm(request.POST, request.FILES)
        if form.is_valid():
            rows = form.cleaned_data.get("shop_announcement_media")
            if rows is not None:
                sync_shop_announcement_frames(
                    cfg,
                    rows,
                    uploaded_by=request.user if request.user.is_authenticated else None,
                )
            messages.success(request, _("Shop announcements saved."))
            return HttpResponseRedirect(reverse("admin:core_appconfig_shop_announcements"))
        messages.error(request, _("Fix the errors below and try again."))
    else:
        form = ShopAnnouncementConfigForm()

    context = {
        **model_admin.admin_site.each_context(request),
        "title": _("Shop announcements"),
        "opts": model_admin.model._meta,
        "form": form,
        "dashboard_config_url": reverse("admin:index") + "#config",
    }
    return TemplateResponse(request, "admin/core/shop_announcements.html", context)