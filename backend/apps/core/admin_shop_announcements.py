"""Shop announcement slides — standard admin list + add/change forms."""

from __future__ import annotations

from django import forms
from django.contrib import admin
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin as UnfoldModelAdmin
from unfold.widgets import UnfoldBooleanSwitchWidget

from .admin_site import admin_site
from .models import ShopAnnouncementFrame, ShopAnnouncementMediaVariant
from .services import get_or_create_app_config
from .shop_announcements import (
    SHOP_ANNOUNCEMENT_APPEARANCES,
    SHOP_ANNOUNCEMENT_LOCALES,
    _media_from_upload,
    invalidate_shop_announcements_public_cache,
    normalize_announcement_href,
    shop_announcement_all_upload_field_names,
    shop_announcement_frame_rows,
    shop_announcement_upload_field_names,
    shop_announcement_variant_key_for_field,
)

_LOCALE_LABELS = {"en": _("English"), "ru": _("Russian"), "uz": _("Uzbek")}
_APPEARANCE_LABELS = {"light": _("Light theme"), "dark": _("Dark theme")}


class ShopAnnouncementFrameForm(forms.ModelForm):
    image = forms.ImageField(required=False)

    class Meta:
        model = ShopAnnouncementFrame
        fields = ("href", "same_image_all_locales", "same_image_all_themes")
        widgets = {
            "same_image_all_locales": UnfoldBooleanSwitchWidget,
            "same_image_all_themes": UnfoldBooleanSwitchWidget,
        }
        help_texts = {
            "href": _("https://… for external sites, or /shop, /tasks, /profile/settings for in-app navigation."),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["same_image_all_locales"].label = _("Same image for all languages")
        self.fields["same_image_all_themes"].label = _("Same image for light and dark theme")
        for name in shop_announcement_all_upload_field_names():
            self._style_image_field(name)

    def _style_image_field(self, name: str) -> None:
        field = self.fields.get(name)
        if field is None:
            return
        key = shop_announcement_variant_key_for_field(name)
        if key is None:
            return
        locale, appearance = key
        if locale == "all" and appearance == "any":
            label = _("Image (all languages, both themes)")
        elif locale == "all" and appearance in _APPEARANCE_LABELS:
            label = _APPEARANCE_LABELS[appearance]
        elif appearance == "any" and locale in _LOCALE_LABELS:
            label = _LOCALE_LABELS[locale]
        else:
            label = f"{_LOCALE_LABELS.get(locale, locale)} — {_APPEARANCE_LABELS.get(appearance, appearance)}"
        field.label = label
        field.help_text = _("1200×322 px.")
        field.required = False

    def clean_href(self):
        raw = (self.cleaned_data.get("href") or "").strip()
        try:
            return normalize_announcement_href(raw)
        except ValueError as exc:
            raise forms.ValidationError(
                _("Enter https://… or an in-app path like /shop.")
            ) from exc

    def _has_stored_variant(self, locale: str, appearance: str) -> bool:
        if not self.instance.pk:
            return False
        return self.instance.media_variants.filter(locale=locale, appearance=appearance).exists()

    def clean(self):
        cleaned = super().clean()
        same_locales = bool(cleaned.get("same_image_all_locales"))
        same_themes = bool(cleaned.get("same_image_all_themes"))
        for field_name in shop_announcement_upload_field_names(
            same_locales=same_locales,
            same_themes=same_themes,
        ):
            upload = cleaned.get(field_name)
            key = shop_announcement_variant_key_for_field(field_name)
            if key is None:
                continue
            locale, appearance = key
            has_stored = self._has_stored_variant(locale, appearance)
            has_legacy_media = bool(self.instance.pk and self.instance.media_id)
            if not upload and not has_stored:
                if same_locales and same_themes and has_legacy_media:
                    continue
                self.add_error(field_name, _("Upload an image for this slot."))
        return cleaned


for _upload_name in shop_announcement_all_upload_field_names():
    if _upload_name == "image":
        continue
    ShopAnnouncementFrameForm.base_fields[_upload_name] = forms.ImageField(required=False)


@admin.register(ShopAnnouncementFrame, site=admin_site)
class ShopAnnouncementFrameAdmin(UnfoldModelAdmin):
    form = ShopAnnouncementFrameForm

    class Media:
        js = ("core/js/admin_shop_announcement_frame.js",)

    list_display = (
        "preview_display",
        "href_display",
        "same_image_all_locales",
        "same_image_all_themes",
    )
    list_display_links = ("href_display",)
    list_filter = ("same_image_all_locales", "same_image_all_themes")
    ordering = ("sort_order", "pk")
    search_fields = ("href", "media__title")
    list_select_related = ("media",)

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        cfg = get_or_create_app_config()
        return qs.filter(app_config=cfg).prefetch_related("media_variants__media")

    def get_fields(self, request, obj=None):
        fields: list[str] = [
            "href",
            "same_image_all_locales",
            "same_image_all_themes",
            *shop_announcement_all_upload_field_names(),
        ]
        if obj is not None:
            fields.append("preview_display")
        return fields

    def get_form(self, request, obj=None, change=False, **kwargs):
        # Model fields + every non-model upload slot on ShopAnnouncementFrameForm.
        seen: set[str] = set()
        form_fields: list[str] = []
        for name in (
            *ShopAnnouncementFrameForm.Meta.fields,
            *shop_announcement_all_upload_field_names(),
        ):
            if name in seen:
                continue
            seen.add(name)
            form_fields.append(name)
        kwargs["fields"] = form_fields
        return super().get_form(request, obj, change=change, **kwargs)

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return ()
        return ("preview_display",)

    def get_changeform_initial_data(self, request):
        initial = super().get_changeform_initial_data(request)
        initial.setdefault("same_image_all_locales", True)
        initial.setdefault("same_image_all_themes", True)
        return initial

    @admin.display(description=_("Предпросмотр"))
    def preview_display(self, obj: ShopAnnouncementFrame | None = None):
        if obj is None or not obj.pk:
            return "—"
        cfg = get_or_create_app_config()
        rows = shop_announcement_frame_rows(cfg, locale="en")
        row = next((r for r in rows if r.get("frame_id") == str(obj.pk)), None)
        if not row:
            return "—"
        url = row.get("url_light") or row.get("url_dark") or row.get("url") or ""
        if not url:
            return "—"
        return format_html(
            '<img src="{}" alt="" style="width:120px;max-width:100%;height:auto;border-radius:6px">',
            url,
        )

    @admin.display(description=_("Ссылка"), ordering="href")
    def href_display(self, obj: ShopAnnouncementFrame | None = None):
        if obj is None:
            return "—"
        text = (obj.href or "")[:80]
        return text or "—"

    def save_model(self, request, obj, form, change):
        cfg = get_or_create_app_config()
        obj.app_config = cfg
        if not change:
            last = (
                ShopAnnouncementFrame.objects.filter(app_config=cfg)
                .order_by("-sort_order")
                .values_list("sort_order", flat=True)
                .first()
            )
            obj.sort_order = int(last or -1) + 1
        same_locales = bool(form.cleaned_data.get("same_image_all_locales"))
        same_themes = bool(form.cleaned_data.get("same_image_all_themes"))
        title = (obj.href or "")[:128]
        uploaded_by = request.user if request.user.is_authenticated else None

        field_names = shop_announcement_upload_field_names(
            same_locales=same_locales,
            same_themes=same_themes,
        )
        uploads = {name: form.cleaned_data.get(name) for name in field_names}

        if same_locales and same_themes:
            upload = uploads.get("image")
            if upload:
                obj.media = _media_from_upload(
                    upload=upload,
                    title=title or "Shop announcement",
                    uploaded_by=uploaded_by,
                )
        elif not obj.media_id:
            first_upload = next((u for u in uploads.values() if u), None)
            if first_upload:
                obj.media = _media_from_upload(
                    upload=first_upload,
                    title=title or "Shop announcement",
                    uploaded_by=uploaded_by,
                )

        prior_variants: dict[tuple[str, str], object] = {}
        if obj.pk:
            prior_variants = {
                (row.locale, row.appearance): row.media
                for row in obj.media_variants.select_related("media").all()
            }

        super().save_model(request, obj, form, change)

        ShopAnnouncementMediaVariant.objects.filter(frame=obj).delete()
        if not (same_locales and same_themes):
            for field_name in field_names:
                key = shop_announcement_variant_key_for_field(field_name)
                if key is None:
                    continue
                locale, appearance = key
                upload = uploads.get(field_name)
                if upload:
                    asset = _media_from_upload(
                        upload=upload,
                        title=f"{title or 'Shop announcement'} [{field_name}]",
                        uploaded_by=uploaded_by,
                    )
                elif prior_variants.get((locale, appearance)):
                    asset = prior_variants[(locale, appearance)]
                else:
                    continue
                ShopAnnouncementMediaVariant.objects.create(
                    frame=obj,
                    locale=locale,
                    appearance=appearance,
                    media=asset,
                )
            if not obj.media_id:
                first_var = obj.media_variants.select_related("media").first()
                if first_var:
                    obj.media = first_var.media
                    obj.save(update_fields=["media", "updated_at"])

        invalidate_shop_announcements_public_cache()

    def delete_model(self, request, obj):
        super().delete_model(request, obj)
        invalidate_shop_announcements_public_cache()

    def delete_queryset(self, request, queryset):
        super().delete_queryset(request, queryset)
        invalidate_shop_announcements_public_cache()