"""Shop announcement slides — standard admin list + add/change forms."""

from __future__ import annotations

from django import forms
from django.contrib import admin
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from unfold.admin import ModelAdmin as UnfoldModelAdmin

from .admin_site import admin_site
from .models import ShopAnnouncementFrame
from .services import get_or_create_app_config
from .shop_announcements import (
    _media_from_upload,
    invalidate_shop_announcements_public_cache,
    normalize_announcement_href,
    shop_announcement_frame_rows,
)


class ShopAnnouncementFrameForm(forms.ModelForm):
    image = forms.ImageField(
        label=_("Image"),
        required=False,
        help_text=_("1200×322 px recommended. Center-cropped on upload if needed."),
    )

    class Meta:
        model = ShopAnnouncementFrame
        fields = ("href", "sort_order")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields["image"].required = True

    def clean_href(self):
        raw = (self.cleaned_data.get("href") or "").strip()
        try:
            return normalize_announcement_href(raw)
        except ValueError as exc:
            raise forms.ValidationError(_("Enter a valid https:// link.")) from exc

    def clean(self):
        cleaned = super().clean()
        upload = cleaned.get("image")
        if not self.instance.pk and not upload:
            self.add_error("image", _("Upload an image for a new slide."))
        if self.instance.pk and not upload and not self.instance.media_id:
            self.add_error("image", _("Upload an image."))
        return cleaned


@admin.register(ShopAnnouncementFrame, site=admin_site)
class ShopAnnouncementFrameAdmin(UnfoldModelAdmin):
    form = ShopAnnouncementFrameForm
    list_display = ("preview_display", "href_display", "sort_order", "updated_at")
    list_display_links = ("href_display",)
    list_editable = ("sort_order",)
    ordering = ("sort_order", "pk")
    search_fields = ("href", "media__title")
    list_select_related = ("media",)
    readonly_fields = ("preview_display",)

    def get_fields(self, request, obj=None):
        if obj is None:
            return ("href", "sort_order", "image")
        return ("href", "sort_order", "image", "preview_display")

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        cfg = get_or_create_app_config()
        return qs.filter(app_config=cfg)

    def get_changeform_initial_data(self, request):
        initial = super().get_changeform_initial_data(request)
        cfg = get_or_create_app_config()
        last = (
            ShopAnnouncementFrame.objects.filter(app_config=cfg)
            .order_by("-sort_order")
            .values_list("sort_order", flat=True)
            .first()
        )
        initial.setdefault("sort_order", int(last or -1) + 1)
        return initial

    @admin.display(description=_("Preview"))
    def preview_display(self, obj: ShopAnnouncementFrame | None = None):
        if obj is None or not obj.media_id:
            return "—"
        rows = shop_announcement_frame_rows(get_or_create_app_config())
        url = ""
        for row in rows:
            if row.get("frame_id") == str(obj.pk):
                url = row.get("url") or ""
                break
        if not url:
            return "—"
        return format_html(
            '<img src="{}" alt="" style="width:160px;max-width:100%;height:auto;border-radius:6px">',
            url,
        )

    @admin.display(description=_("Link"), ordering="href")
    def href_display(self, obj: ShopAnnouncementFrame | None = None):
        if obj is None:
            return "—"
        text = (obj.href or "")[:80]
        return text or "—"

    def save_model(self, request, obj, form, change):
        cfg = get_or_create_app_config()
        obj.app_config = cfg
        upload = form.cleaned_data.get("image")
        title = (obj.href or "")[:128]
        if upload:
            obj.media = _media_from_upload(
                upload=upload,
                title=title or "Shop announcement",
                uploaded_by=request.user if request.user.is_authenticated else None,
            )
        super().save_model(request, obj, form, change)
        invalidate_shop_announcements_public_cache()

    def delete_model(self, request, obj):
        super().delete_model(request, obj)
        invalidate_shop_announcements_public_cache()

    def delete_queryset(self, request, queryset):
        super().delete_queryset(request, queryset)
        invalidate_shop_announcements_public_cache()