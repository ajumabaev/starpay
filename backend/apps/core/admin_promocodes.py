"""Django admin for promo codes."""

from __future__ import annotations

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin as UnfoldModelAdmin
from unfold.decorators import action

from .admin_labels import apply_admin_model_labels
from .admin_site import admin_site
from .exceptions import ClientError
from .models import PromoCode, PromoCodeRedemption
from .promo_codes import normalize_promo_code

apply_admin_model_labels((PromoCode, PromoCodeRedemption))


class PromoCodeAdminForm(forms.ModelForm):
    class Meta:
        model = PromoCode
        fields = (
            "code",
            "stars_amount",
            "max_redemptions",
            "expires_at",
            "internal_note",
        )

    def clean_code(self):
        code = normalize_promo_code(self.cleaned_data.get("code") or "")
        if len(code) != 5:
            raise ValidationError(_("Code must be exactly 5 letters or digits."))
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
        return cleaned


@admin.register(PromoCode, site=admin_site)
class PromoCodeAdmin(UnfoldModelAdmin):
    form = PromoCodeAdminForm
    list_display = (
        "code",
        "stars_amount",
        "redemption_usage_display",
        "expires_at",
        "ended_at",
        "created_at",
    )
    list_filter = ("ended_at",)
    search_fields = ("code", "internal_note")
    ordering = ("-created_at",)
    readonly_fields = (
        "kind",
        "redemption_count",
        "ended_at",
        "ended_by",
        "created_at",
        "updated_at",
    )
    actions_detail = ["end_promo_code"]

    fieldsets = (
        (
            None,
            {
                "fields": (
                    "code",
                    "stars_amount",
                    "max_redemptions",
                    "expires_at",
                    "internal_note",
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
                    "ended_by",
                    "created_at",
                    "updated_at",
                ),
            },
        ),
    )

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if obj and int(obj.redemption_count or 0) > 0 and "code" not in readonly:
            readonly.append("code")
        return readonly

    @admin.display(description=_("Uses"))
    def redemption_usage_display(self, obj: PromoCode) -> str:
        used = int(obj.redemption_count or 0)
        cap = obj.max_redemptions
        if cap is None:
            return f"{used} / ∞"
        return f"{used} / {cap}"

    def get_actions_detail(self, request, object_id):
        obj = self.get_object(request, object_id)
        if not obj or obj.ended_at is not None:
            return []
        return list(super().get_actions_detail(request, object_id))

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
    list_display = ("promo_code", "user", "stars_amount", "created_at")
    list_filter = ("created_at",)
    search_fields = ("promo_code__code", "user__telegram_id", "user__username")
    ordering = ("-created_at",)
    readonly_fields = (
        "promo_code",
        "user",
        "stars_amount",
        "reward_ledger_entry",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False