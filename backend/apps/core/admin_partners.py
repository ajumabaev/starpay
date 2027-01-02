"""Partner settings. Cards, wallets and accounts are edited by partners in the console."""

from __future__ import annotations

from django import forms
from django.contrib import admin, messages
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin as UnfoldModelAdmin
from unfold.admin import TabularInline
from unfold.widgets import (
    UnfoldAdminPasswordWidget,
    UnfoldAdminTextInputWidget,
    UnfoldBooleanWidget,
)

from . import partner_lifecycle
from .admin_site import admin_site
from .exceptions import ClientError
from .masking import mask_card_number
from .models import Partner, PartnerCard, PartnerTelegramAccount, PartnerWallet


class ReadOnlyMixin:
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class PartnerCardInline(ReadOnlyMixin, TabularInline):
    model = PartnerCard
    extra = 0
    fields = readonly_fields = ("brand", "number_masked", "first_name", "last_name")

    @admin.display(description=_("Card number"))
    def number_masked(self, obj):
        return mask_card_number(obj.number)


class PartnerWalletInline(ReadOnlyMixin, TabularInline):
    model = PartnerWallet
    extra = 0
    fields = readonly_fields = ("version", "address")


class PartnerTelegramAccountInline(ReadOnlyMixin, TabularInline):
    model = PartnerTelegramAccount
    extra = 0
    fields = readonly_fields = ("phone_masked", "roles", "is_authorized")

    @admin.display(description=_("Phone"))
    def phone_masked(self, obj):
        return obj.masked_phone


class PartnerForm(forms.ModelForm):
    login = forms.CharField(label=_("Username"), max_length=32, required=False, widget=UnfoldAdminTextInputWidget)
    new_password = forms.CharField(
        label=_("New password"), required=False, strip=True, widget=UnfoldAdminPasswordWidget(render_value=False)
    )
    blocked = forms.BooleanField(label=_("Blocked"), required=False, widget=UnfoldBooleanWidget)
    frozen = forms.BooleanField(label=_("Frozen (read-only)"), required=False, widget=UnfoldBooleanWidget)
    delete_account = forms.BooleanField(
        label=_("Delete partner account (cannot be undone)"), required=False, widget=UnfoldBooleanWidget
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.created = None
        if self.instance.pk:
            self.initial.update(
                login=self.instance.username, blocked=self.instance.is_blocked, frozen=self.instance.is_frozen
            )

    def clean(self):
        data = super().clean()
        if self.instance.pk or self.errors:
            return data
        if not data.get("login") or not data.get("new_password"):
            raise forms.ValidationError(_("Username and password are required."))
        # Last validation step: Console assigns the partner ID.
        try:
            self.created = partner_lifecycle.create_partner(
                login=data["login"], password=data["new_password"], name=data.get("name", "")
            )
        except ClientError as exc:
            raise forms.ValidationError(exc.client_message) from exc
        return data


LIMIT_FIELDS = (
    "max_order_amount_uzs",
    "max_open_orders",
    "debt_limit_uzs",
    "commission_percent",
    "commission_stars_percent",
    "commission_premium_percent",
    "commission_gifts_percent",
)


@admin.register(Partner, site=admin_site)
class PartnerAdmin(UnfoldModelAdmin):
    """StarPay staff manage the account, limit and commissions; partner data stays read-only."""

    form = PartnerForm
    list_display = ("external_id", "name", "username", "is_blocked", "is_frozen", "deleted_at", "commission_percent")
    list_filter = ("is_blocked", "is_frozen")
    search_fields = ("external_id", "name", "username", "notify_telegram")
    readonly_fields = ("external_id", "notify_telegram", "freeze_reason", "deleted_at", "created_at", "updated_at")
    inlines = (PartnerCardInline, PartnerWalletInline, PartnerTelegramAccountInline)

    def get_queryset(self, request):
        # Tombstones stay in the database for order history, but not in the list.
        return super().get_queryset(request).filter(deleted_at__isnull=True)

    def get_fields(self, request, obj=None):
        if obj is None:
            return ("name", "login", "new_password", *LIMIT_FIELDS)
        account = () if obj.deleted_at else ("login", "new_password", "blocked", "frozen", "delete_account")
        return (
            "external_id",
            "name",
            *account,
            "notify_telegram",
            "freeze_reason",
            *LIMIT_FIELDS,
            "deleted_at",
            "created_at",
            "updated_at",
        )

    def get_inlines(self, request, obj):
        return self.inlines if obj else ()

    def has_change_permission(self, request, obj=None):
        if obj is not None and obj.deleted_at:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        # Soft delete only, through the form: rows anchor order history.
        return False

    def save_model(self, request, obj, form, change):
        data = form.cleaned_data
        if not change:
            created = form.created
            for field in LIMIT_FIELDS:
                setattr(created, field, getattr(obj, field))
            created.save()
            obj.__dict__.update(created.__dict__)
            return
        edited = [field for field in ("name", *LIMIT_FIELDS) if field in form.changed_data]
        if edited:
            obj.save(update_fields=[*edited, "updated_at"])
            from .partner_routing import rebuild_ready_partners

            rebuild_ready_partners()
        try:
            if data.get("delete_account"):
                self._report(request, partner_lifecycle.delete_partner(obj))
                return
            login = data.get("login", "") if "login" in form.changed_data else ""
            if login or data.get("new_password"):
                partner_lifecycle.change_credentials(obj, login=login, password=data.get("new_password", ""))
            if "blocked" in form.changed_data:
                self._report(request, partner_lifecycle.set_blocked(obj, data["blocked"]))
            if "frozen" in form.changed_data:
                self._report(request, partner_lifecycle.set_frozen(obj, data["frozen"]))
                obj.freeze_reason = Partner.FREEZE_ADMIN if data["frozen"] else ""
                obj.save(update_fields=["freeze_reason", "updated_at"])
            if "debt_limit_uzs" in form.changed_data:
                from .partner_debt import sync_debt_freeze

                sync_debt_freeze(obj)
        except ClientError as exc:
            messages.error(request, exc.client_message)

    def _report(self, request, result):
        if result["held"]:
            messages.warning(
                request,
                _("%(count)s orders stay with the partner until their payout is verified.") % {"count": result["held"]},
            )
