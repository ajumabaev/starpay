"""Django admin for promo codes."""

from __future__ import annotations

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db.models import Prefetch
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils.html import format_html
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin as UnfoldModelAdmin, TabularInline
from unfold.decorators import action

from .admin_badges import status_badge
from .admin_labels import apply_admin_model_labels
from .admin_site import admin_site
from .exceptions import ClientError
from .models import PromoCode, PromoCodeRedemption
from .promo_codes import (
    PROMO_CODE_LENGTH,
    generate_unique_promo_code,
    normalize_promo_code,
)

apply_admin_model_labels((PromoCode, PromoCodeRedemption))


class PromoCodeAdminForm(forms.ModelForm):
    class Meta:
        model = PromoCode
        fields = (
            "code",
            "stars_amount",
            "max_redemptions",
            "expires_at",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields.get("code")
        if field is None:
            return
        field.required = False
        field.help_text = str(_("Leave empty to generate automatically."))

    def clean_code(self):
        raw = (self.cleaned_data.get("code") or "").strip()
        if not raw:
            return ""
        code = normalize_promo_code(raw)
        if len(code) != PROMO_CODE_LENGTH:
            raise ValidationError(_("Code must be exactly 5 letters or digits."))
        qs = PromoCode.objects.filter(code=code)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError(_("This promo code is already in use."))
        return code

    def clean(self):
        cleaned = super().clean()
        max_redemptions = cleaned.get("max_redemptions")
        stars_amount = cleaned.get("stars_amount")
        if stars_amount is not None and int(stars_amount) <= 0:
            self.add_error("stars_amount", _("Must be greater than zero."))
        instance = self.instance
        if instance.pk and max_redemptions is not None:
            used = int(instance.redemption_count or 0)
            if int(max_redemptions) < used:
                self.add_error(
                    "max_redemptions",
                    _("Cannot be less than current activations (%(n)s).") % {"n": used},
                )
        if "code" in self.fields:
            code = (cleaned.get("code") or "").strip()
            if not code and not instance.pk:
                cleaned["code"] = generate_unique_promo_code()
            elif not code and instance.pk:
                self.add_error("code", _("Code is required."))
        return cleaned


def _admin_user_link(user) -> str:
    label = f"#{user.pk}"
    if user.telegram_username:
        label = f"@{user.telegram_username}"
    url = reverse("admin:core_user_change", args=[user.pk])
    return format_html(
        '<a href="{}" class="text-font-default-light hover:underline dark:text-font-default-dark">{}</a>',
        url,
        label,
    )


class PromoCodeRedemptionInline(TabularInline):
    """Read-only activations on the promo code detail page."""

    model = PromoCodeRedemption
    fk_name = "promo_code"
    extra = 0
    can_delete = False
    show_change_link = True
    ordering = ("-created_at",)
    fields = ("user_link", "stars_amount", "created_at")
    readonly_fields = ("user_link", "stars_amount", "created_at")
    verbose_name = _("Activation")
    verbose_name_plural = _("Activations")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user")

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description=_("User"), ordering="user")
    def user_link(self, obj: PromoCodeRedemption | None = None):
        if obj is None or obj.user_id is None:
            return "—"
        return _admin_user_link(obj.user)


@admin.register(PromoCode, site=admin_site)
class PromoCodeAdmin(UnfoldModelAdmin):
    form = PromoCodeAdminForm
    inlines = (PromoCodeRedemptionInline,)
    list_display = (
        "code",
        "stars_amount",
        "status_display",
        "redemption_usage_display",
        "expires_at",
        "created_at",
    )
    list_display_links = ("code",)
    list_filter = ("kind",)
    search_fields = ("code",)
    ordering = ("-created_at",)
    readonly_fields = (
        "kind",
        "redemption_count",
        "ended_at",
        "ended_by_display",
        "created_at",
        "updated_at",
    )
    actions_detail = ["end_promo_code"]
    date_hierarchy = "created_at"

    fieldsets = (
        (
            None,
            {
                "fields": (
                    "code",
                    "stars_amount",
                    "max_redemptions",
                    "expires_at",
                ),
            },
        ),
        (
            _("Status"),
            {
                "fields": (
                    "kind",
                    "redemption_count",
                    "ended_at",
                    "ended_by_display",
                    "created_at",
                    "updated_at",
                ),
            },
        ),
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request).select_related("ended_by")
        if getattr(request, "resolver_match", None) and request.resolver_match.url_name == "core_promocode_change":
            qs = qs.prefetch_related(
                Prefetch(
                    "redemptions",
                    queryset=PromoCodeRedemption.objects.select_related("user").order_by(
                        "-created_at"
                    ),
                )
            )
        return qs

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if obj and int(obj.redemption_count or 0) > 0 and "code" not in readonly:
            readonly.append("code")
        return readonly

    @staticmethod
    def _is_live(obj: PromoCode) -> bool:
        if obj.ended_at is not None:
            return False
        exp = obj.expires_at
        if exp is not None and timezone.now() >= exp:
            return False
        cap = obj.max_redemptions
        if cap is not None and int(obj.redemption_count or 0) >= int(cap):
            return False
        return True

    @admin.display(description=_("Status"))
    def status_display(self, obj: PromoCode | None = None) -> str:
        if obj is None:
            return "—"
        if obj.ended_at is not None:
            return status_badge("inactive", label=str(_("Ended")))
        if obj.expires_at is not None and timezone.now() >= obj.expires_at:
            return status_badge("inactive", label=str(_("Expired")))
        cap = obj.max_redemptions
        if cap is not None and int(obj.redemption_count or 0) >= int(cap):
            return status_badge("inactive", label=str(_("Exhausted")))
        return status_badge("active", label=str(_("Active_f")))

    @admin.display(description=_("Ended by"))
    def ended_by_display(self, obj: PromoCode | None = None):
        if obj is None or obj.ended_by_id is None:
            return "—"
        user = obj.ended_by
        label = str(user).strip() or f"#{user.pk}"
        url = reverse("admin:core_user_change", args=[user.pk])
        return format_html(
            '<a href="{}" class="text-font-default-light hover:underline dark:text-font-default-dark">{}</a>',
            url,
            label,
        )

    @admin.display(description=_("Uses"))
    def redemption_usage_display(self, obj: PromoCode) -> str:
        used = int(obj.redemption_count or 0)
        cap = obj.max_redemptions
        if cap is None:
            return f"{used} / ∞"
        return f"{used} / {cap}"

    def get_actions_detail(self, request, object_id):
        actions = list(super().get_actions_detail(request, object_id))
        if not actions:
            return actions
        # Hide detail action when already ended (avoid extra get_object during changeform setup).
        if not PromoCode.objects.filter(pk=object_id, ended_at__isnull=True).exists():
            return []
        return actions

    def _redirect_change(self, object_id):
        opts = self.model._meta
        return HttpResponseRedirect(
            reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[object_id])
        )

    @action(description=_("End promocode"))
    def end_promo_code(self, request, object_id):
        from .promo_codes import admin_end_promo_code

        try:
            promo = admin_end_promo_code(promo_id=str(object_id), admin_user=request.user)
        except PromoCode.DoesNotExist:
            messages.error(request, _("Promo code not found."))
            return self._redirect_change(object_id)
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
            return self._redirect_change(object_id)

        if promo.ended_at:
            messages.success(
                request,
                _("Promo code ended at %(at)s.") % {"at": timezone.localtime(promo.ended_at)},
            )
        return self._redirect_change(object_id)


@admin.register(PromoCodeRedemption, site=admin_site)
class PromoCodeRedemptionAdmin(UnfoldModelAdmin):
    list_display = ("promo_code", "user_display", "stars_amount", "created_at")
    list_filter = ("created_at",)
    search_fields = ("promo_code__code", "user__telegram_id", "user__telegram_username")
    list_select_related = ("promo_code", "user")
    ordering = ("-created_at",)
    date_hierarchy = "created_at"
    readonly_fields = (
        "promo_code",
        "user",
        "stars_amount",
        "reward_ledger_entry",
        "created_at",
    )

    @admin.display(description=_("User"), ordering="user")
    def user_display(self, obj: PromoCodeRedemption | None = None):
        if obj is None or obj.user_id is None:
            return "—"
        return _admin_user_link(obj.user)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False