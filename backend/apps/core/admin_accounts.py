"""Account hub admin: monitor / gifts / shared Telethon API."""

from __future__ import annotations

import logging

from django import forms
from django.contrib import admin, messages
from django.http import HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from telethon.errors import (
    FloodWaitError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberInvalidError,
    SessionPasswordNeededError,
)
from unfold.admin import ModelAdmin as UnfoldModelAdmin
from unfold.widgets import (
    UnfoldAdminPasswordWidget,
    UnfoldAdminTextInputWidget,
    UnfoldBooleanSwitchWidget,
)

from .admin_badges import status_badge
from .admin_site import admin_site
from .masking import mask_phone
from .models import Account, shared_telethon_api_credentials
from .services import (
    get_dedicated_gift_account,
    get_dedicated_nft_custody_account,
    get_monitor_account,
    get_nft_custody_account,
    get_or_create_app_config,
)
from .telethon_auth import (
    confirm_login_code,
    confirm_login_password,
    is_session_authorized,
    logout_session,
    send_login_code,
)

logger = logging.getLogger(__name__)


class TelethonOTPForm(forms.Form):
    code = forms.CharField(
        label=_("Login code"),
        max_length=16,
        widget=UnfoldAdminTextInputWidget(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}),
    )
    step = forms.CharField(widget=forms.HiddenInput(), initial="otp", required=False)
    next = forms.CharField(widget=forms.HiddenInput(), required=False)


class TelethonPasswordForm(forms.Form):
    password = forms.CharField(
        label=_("2FA password"),
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "current-password"}),
    )
    step = forms.CharField(widget=forms.HiddenInput(), initial="password", required=False)
    next = forms.CharField(widget=forms.HiddenInput(), required=False)


class MonitorPhoneForm(forms.Form):
    phone = forms.CharField(
        label=_("Phone"),
        required=False,
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "off"}),
    )

    def __init__(self, *args, account: Account | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account
        if account and account.phone:
            self.fields["phone"].widget.attrs["placeholder"] = "••••••••••••••••"
            self.fields["phone"].help_text = ""


class GiftPhoneForm(forms.Form):
    phone = forms.CharField(
        label=_("Phone"),
        required=False,
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "off"}),
    )

    def __init__(self, *args, account: Account | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account
        if account and account.phone:
            self.fields["phone"].widget.attrs["placeholder"] = "••••••••••••••••"
            self.fields["phone"].help_text = ""


class GiftsUseMonitorForm(forms.Form):
    gifts_use_monitor_account = forms.BooleanField(
        label=_("Use payment monitor"),
        required=False,
        widget=UnfoldBooleanSwitchWidget,
    )


class NftCustodyUseGiftOpsForm(forms.Form):
    nft_custody_use_gift_ops_account = forms.BooleanField(
        label=_("Reuse gift-ops account for NFT custody"),
        required=False,
        help_text=_(
            "When enabled, deposited collectibles are held on the gift-ops Telethon session "
            "(or monitor when gifts use the monitor). Disable to configure a dedicated custody phone."
        ),
    )


class CustodyPhoneForm(forms.Form):
    phone = forms.CharField(
        label=_("Phone"),
        required=False,
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "off"}),
    )

    def __init__(self, *args, account: Account | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account
        if account and account.phone:
            self.fields["phone"].widget.attrs["placeholder"] = "•••••••• (encrypted)"
            self.fields["phone"].help_text = _("Leave empty to keep the current phone.")


class TelethonApiForm(forms.Form):
    api_id = forms.CharField(
        label=_("API ID"),
        required=False,
        widget=UnfoldAdminTextInputWidget(attrs={"autocomplete": "off"}),
    )
    api_hash = forms.CharField(
        label=_("API hash"),
        required=False,
        widget=UnfoldAdminTextInputWidget(attrs={"autocomplete": "off"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        api_id, api_hash = shared_telethon_api_credentials()
        if api_id:
            self.fields["api_id"].widget.attrs["placeholder"] = "••••••••••••••••"
            self.fields["api_id"].help_text = ""
        if api_hash:
            self.fields["api_hash"].widget.attrs["placeholder"] = "••••••••••••••••"
            self.fields["api_hash"].help_text = ""


def _api_home_account() -> Account | None:
    """Row that stores shared api_id/hash (prefer first account with credentials)."""
    for row in Account.objects.order_by("id"):
        if row.api_id and row.api_hash:
            return row
    return Account.objects.order_by("id").first()


def _ensure_monitor_account() -> Account:
    row = get_monitor_account()
    if row:
        return row
    if Account.objects.count() >= Account.MAX_ACCOUNTS:
        # At cap: adopt a non-gift row only — never steal the dedicated gift phone.
        row = Account.objects.filter(gift_ops=False).order_by("id").first()
        if row:
            return row
        raise ValueError("Account limit reached; free a non-gift account for the monitor role")
    return Account.objects.create()


def _ensure_gift_account(*, monitor: Account | None) -> Account | None:
    row = get_dedicated_gift_account()
    if row:
        return row
    if Account.objects.count() >= Account.MAX_ACCOUNTS:
        # Reuse a non-monitor row if present.
        qs = Account.objects.order_by("id")
        if monitor:
            qs = qs.exclude(pk=monitor.pk)
        return qs.first()
    return Account.objects.create(gift_ops=True, monitor_enabled=False)


def _ensure_custody_account() -> Account | None:
    row = get_dedicated_nft_custody_account()
    if row:
        return row
    if Account.objects.count() >= Account.MAX_ACCOUNTS:
        return (
            Account.objects.filter(nft_custody=False, gift_ops=False, monitor_enabled=False)
            .order_by("id")
            .first()
        )
    return Account.objects.create(
        nft_custody=True, gift_ops=False, monitor_enabled=False, nft_parse=False
    )


@admin.register(Account, site=admin_site)
class AccountAdmin(UnfoldModelAdmin):
    list_display = (
        "id",
        "phone_masked",
        "is_authorized",
        "monitor_enabled",
        "gift_ops",
        "nft_custody",
        "nft_parse",
        "telegram_username",
        "updated_at",
    )
    actions_detail = []

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description=_("Phone"))
    def phone_masked(self, obj=None):
        return mask_phone(obj.phone) if obj else ""

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                "hub/",
                self.admin_site.admin_view(self.hub_view),
                name="core_account_hub",
            ),
            path(
                "monitor/",
                self.admin_site.admin_view(self.monitor_view),
                name="core_account_monitor",
            ),
            path(
                "gifts/",
                self.admin_site.admin_view(self.gifts_view),
                name="core_account_gifts",
            ),
            path(
                "nft-custody/",
                self.admin_site.admin_view(self.nft_custody_view),
                name="core_account_nft_custody",
            ),
            path(
                "api/",
                self.admin_site.admin_view(self.api_view),
                name="core_account_api",
            ),
            path(
                "<path:object_id>/telethon-auth/",
                self.admin_site.admin_view(self.telethon_auth_view),
                name="core_account_telethon_auth",
            ),
            path(
                "<path:object_id>/telethon-check/",
                self.admin_site.admin_view(self.telethon_check_view),
                name="core_account_telethon_check",
            ),
            path(
                "<path:object_id>/telethon-logout/",
                self.admin_site.admin_view(self.telethon_logout_view),
                name="core_account_telethon_logout",
            ),
        ]
        return custom + urls

    def changelist_view(self, request, extra_context=None):
        return HttpResponseRedirect(reverse("admin:core_account_hub"))

    def change_view(self, request, object_id, form_url="", extra_context=None):
        return HttpResponseRedirect(reverse("admin:core_account_hub"))

    def add_view(self, request, form_url="", extra_context=None):
        return HttpResponseRedirect(reverse("admin:core_account_hub"))

    def _role_redirect(self, next_role: str | None):
        if next_role == "gifts":
            return HttpResponseRedirect(reverse("admin:core_account_gifts"))
        if next_role == "nft_custody":
            return HttpResponseRedirect(reverse("admin:core_account_nft_custody"))
        if next_role == "api":
            return HttpResponseRedirect(reverse("admin:core_account_api"))
        if next_role in {"hub", "nft_parse"}:
            return HttpResponseRedirect(reverse("admin:core_account_hub"))
        return HttpResponseRedirect(reverse("admin:core_account_monitor"))

    def _next_role(self, request) -> str:
        role = (request.GET.get("next") or request.POST.get("next") or "monitor").strip()
        if role in {"monitor", "gifts", "nft_custody", "api", "hub"}:
            return role
        return "monitor"

    def _set_monitor_enabled(self, obj: Account, enabled: bool) -> None:
        if obj.monitor_enabled != enabled:
            obj.monitor_enabled = enabled
            obj.save(update_fields=["monitor_enabled", "updated_at"])

    def _telethon_creds(self, obj: Account) -> tuple[str, str]:
        return obj.resolved_api_id(), obj.resolved_api_hash()

    def _refresh_identity(self, obj: Account) -> None:
        try:
            from .telethon_gifts import refresh_account_identity

            refresh_account_identity(obj)
        except Exception:  # noqa: BLE001
            logger.exception("account_identity_refresh_failed account=%s", obj.pk)

    def hub_view(self, request):
        cfg = get_or_create_app_config()
        monitor = get_monitor_account()
        gift = get_dedicated_gift_account()
        custody = get_dedicated_nft_custody_account()
        custody_active = get_nft_custody_account()
        api_id, api_hash = shared_telethon_api_credentials()
        context = {
            **self.admin_site.each_context(request),
            "title": _("Telegram monitoring"),
            "opts": self.model._meta,
            "monitor": monitor,
            "gift": gift,
            "custody": custody,
            "custody_active": custody_active,
            "use_monitor_for_gifts": bool(cfg.gifts_use_monitor_account),
            "use_gift_ops_for_custody": bool(cfg.nft_custody_use_gift_ops_account),
            "nft_inventory_enabled": bool(cfg.nft_inventory_enabled),
            "api_configured": bool(api_id and api_hash),
            "monitor_phone": mask_phone(monitor.phone) if monitor else "",
            "gift_phone": mask_phone(gift.phone) if gift else "",
            "custody_phone": mask_phone(custody.phone) if custody else "",
            "custody_username": (
                (custody_active.telegram_username or "").lstrip("@") if custody_active else ""
            ),
            "monitor_status_badge": status_badge(
                "active" if monitor and monitor.monitor_enabled else "inactive",
                label=str(
                    _("Active_f") if monitor and monitor.monitor_enabled else _("Inactive_f")
                ),
            ),
            "gifts_status_badge": status_badge(
                "active"
                if (
                    (bool(cfg.gifts_use_monitor_account) and monitor and monitor.is_authorized)
                    or (
                        not bool(cfg.gifts_use_monitor_account)
                        and gift
                        and gift.is_authorized
                    )
                )
                else "inactive",
                label=str(
                    _("Active_f")
                    if (
                        (bool(cfg.gifts_use_monitor_account) and monitor and monitor.is_authorized)
                        or (
                            not bool(cfg.gifts_use_monitor_account)
                            and gift
                            and gift.is_authorized
                        )
                    )
                    else _("Inactive_f")
                ),
            ),
        }
        return TemplateResponse(request, "admin/core/account/hub.html", context)

    def _save_monitor_phone_from_post(self, request, account: Account | None) -> Account | None:
        """Persist phone when posted with Auth / Check / monitor actions (no Save button)."""
        form = MonitorPhoneForm(request.POST, account=account)
        if not form.is_valid():
            return account
        phone = (form.cleaned_data.get("phone") or "").strip()
        if not phone and not (account and account.phone):
            return account
        try:
            account = account or _ensure_monitor_account()
        except ValueError as exc:
            messages.error(request, str(exc))
            return account
        if phone:
            account.phone = phone
        account.gift_ops = False
        account.save()
        return account

    def monitor_view(self, request):
        account = get_monitor_account()
        if request.method == "POST":
            action_name = (request.POST.get("action") or "").strip()
            account = self._save_monitor_phone_from_post(request, account)
            if action_name == "monitor_start" and account:
                return self._monitor_start(request, account)
            if action_name == "monitor_stop" and account:
                return self._monitor_stop(request, account)
            if action_name == "auth" and account:
                if not account.phone:
                    messages.error(request, _("Phone is required"))
                    return HttpResponseRedirect(reverse("admin:core_account_monitor"))
                return HttpResponseRedirect(
                    reverse("admin:core_account_telethon_auth", args=[account.pk]) + "?next=monitor"
                )
            if action_name == "check" and account:
                return self.telethon_check_view(request, str(account.pk), next_role="monitor")
            if action_name == "logout" and account:
                return self.telethon_logout_view(request, str(account.pk), next_role="monitor")
            return HttpResponseRedirect(reverse("admin:core_account_monitor"))

        form = MonitorPhoneForm(account=account)
        activity_badge = status_badge(
            "online" if account and account.is_authorized else "offline",
            label=str(_("Authorized") if account and account.is_authorized else _("Unauthorized")),
        )
        status_row_badge = status_badge(
            "active" if account and account.monitor_enabled else "inactive",
            label=str(_("Active_f") if account and account.monitor_enabled else _("Inactive_f")),
        )
        username_html = "—"
        if account:
            raw = (account.telegram_username or "").strip().lstrip("@")
            if raw:
                username_html = format_html(
                    '<a href="{}" target="_blank" rel="noopener noreferrer" '
                    'class="text-primary-600 hover:underline dark:text-primary-500">{}</a>',
                    f"https://t.me/{raw}",
                    raw,
                )

        context = {
            **self.admin_site.each_context(request),
            "title": _("Payment monitor"),
            "opts": self.model._meta,
            "form": form,
            "account": account,
            "hub_url": reverse("admin:core_account_hub"),
            "api_ready": bool(shared_telethon_api_credentials()[0] and shared_telethon_api_credentials()[1]),
            "activity_badge": activity_badge,
            "status_badge": status_row_badge,
            "username_html": username_html,
        }
        return TemplateResponse(request, "admin/core/account/monitor.html", context)

    def _save_gift_phone_from_post(self, request, gift: Account | None, monitor: Account | None) -> Account | None:
        form = GiftPhoneForm(request.POST, account=gift)
        if not form.is_valid():
            return gift
        phone = (form.cleaned_data.get("phone") or "").strip()
        if not phone and not (gift and gift.phone):
            return gift
        gift = gift or _ensure_gift_account(monitor=monitor)
        if gift is None:
            messages.error(request, _("Cannot create a gift account (limit reached)"))
            return None
        if phone:
            gift.phone = phone
        gift.gift_ops = True
        gift.monitor_enabled = False
        gift.save()
        return gift

    def gifts_view(self, request):
        cfg = get_or_create_app_config()
        monitor = get_monitor_account()
        gift = get_dedicated_gift_account()
        use_monitor = bool(cfg.gifts_use_monitor_account)

        if request.method == "POST":
            action_name = (request.POST.get("action") or "").strip()
            if action_name == "save_toggle":
                toggle_form = GiftsUseMonitorForm(request.POST)
                if toggle_form.is_valid():
                    cfg.gifts_use_monitor_account = bool(
                        toggle_form.cleaned_data.get("gifts_use_monitor_account")
                    )
                    cfg.save(update_fields=["gifts_use_monitor_account", "updated_at"])
                return HttpResponseRedirect(reverse("admin:core_account_gifts"))

            if not use_monitor:
                gift = self._save_gift_phone_from_post(request, gift, monitor)
                if action_name == "auth" and gift:
                    if not gift.phone:
                        messages.error(request, _("Phone is required"))
                        return HttpResponseRedirect(reverse("admin:core_account_gifts"))
                    return HttpResponseRedirect(
                        reverse("admin:core_account_telethon_auth", args=[gift.pk]) + "?next=gifts"
                    )
                if action_name == "check" and gift:
                    return self.telethon_check_view(request, str(gift.pk), next_role="gifts")
                if action_name == "logout" and gift:
                    return self.telethon_logout_view(request, str(gift.pk), next_role="gifts")
            return HttpResponseRedirect(reverse("admin:core_account_gifts"))

        toggle_form = GiftsUseMonitorForm(
            initial={"gifts_use_monitor_account": use_monitor}
        )
        phone_form = GiftPhoneForm(account=gift)
        activity_badge = status_badge(
            "online" if gift and gift.is_authorized else "offline",
            label=str(_("Authorized") if gift and gift.is_authorized else _("Unauthorized")),
        )
        username_html = "—"
        if gift:
            raw = (gift.telegram_username or "").strip().lstrip("@")
            if raw:
                username_html = format_html(
                    '<a href="{}" target="_blank" rel="noopener noreferrer" '
                    'class="text-primary-600 hover:underline dark:text-primary-500">{}</a>',
                    f"https://t.me/{raw}",
                    raw,
                )
        context = {
            **self.admin_site.each_context(request),
            "title": _("Gifts account"),
            "opts": self.model._meta,
            "toggle_form": toggle_form,
            "phone_form": phone_form,
            "account": gift,
            "use_monitor": use_monitor,
            "monitor": monitor,
            "hub_url": reverse("admin:core_account_hub"),
            "api_ready": bool(shared_telethon_api_credentials()[0] and shared_telethon_api_credentials()[1]),
            "activity_badge": activity_badge,
            "username_html": username_html,
        }
        return TemplateResponse(request, "admin/core/account/gifts.html", context)

    def nft_custody_view(self, request):
        cfg = get_or_create_app_config()
        custody = get_dedicated_nft_custody_account()
        use_gift_ops = bool(cfg.nft_custody_use_gift_ops_account)
        active = get_nft_custody_account()

        if request.method == "POST":
            action_name = (request.POST.get("action") or "save").strip()
            if action_name == "save_toggle":
                toggle_form = NftCustodyUseGiftOpsForm(request.POST)
                if toggle_form.is_valid():
                    cfg.nft_custody_use_gift_ops_account = bool(
                        toggle_form.cleaned_data.get("nft_custody_use_gift_ops_account")
                    )
                    cfg.save(update_fields=["nft_custody_use_gift_ops_account", "updated_at"])
                    messages.success(request, _("NFT custody settings saved"))
                    return HttpResponseRedirect(reverse("admin:core_account_nft_custody"))
            elif action_name == "save_phone" and not use_gift_ops:
                phone_form = CustodyPhoneForm(request.POST, account=custody)
                if phone_form.is_valid():
                    phone = (phone_form.cleaned_data.get("phone") or "").strip()
                    if not phone and not (custody and custody.phone):
                        messages.error(request, _("Phone is required"))
                    else:
                        custody = custody or _ensure_custody_account()
                        if custody is None:
                            messages.error(request, _("Cannot create a custody account (limit reached)"))
                        else:
                            if phone:
                                custody.phone = phone
                            custody.nft_custody = True
                            custody.save()
                            messages.success(request, _("NFT custody account saved"))
                            return HttpResponseRedirect(reverse("admin:core_account_nft_custody"))
            elif custody and not use_gift_ops:
                if action_name == "auth":
                    return HttpResponseRedirect(
                        reverse("admin:core_account_telethon_auth", args=[custody.pk])
                        + "?next=nft_custody"
                    )
                if action_name == "check":
                    return self.telethon_check_view(
                        request, str(custody.pk), next_role="nft_custody"
                    )
                if action_name == "logout":
                    return self.telethon_logout_view(
                        request, str(custody.pk), next_role="nft_custody"
                    )

        toggle_form = NftCustodyUseGiftOpsForm(
            initial={"nft_custody_use_gift_ops_account": use_gift_ops}
        )
        phone_form = CustodyPhoneForm(account=custody)
        context = {
            **self.admin_site.each_context(request),
            "title": _("NFT custody"),
            "opts": self.model._meta,
            "toggle_form": toggle_form,
            "phone_form": phone_form,
            "account": custody,
            "active": active,
            "use_gift_ops": use_gift_ops,
            "deposit_username": (
                (active.telegram_username or "").lstrip("@") if active else ""
            ),
            "hub_url": reverse("admin:core_account_hub"),
            "api_ready": bool(shared_telethon_api_credentials()[0] and shared_telethon_api_credentials()[1]),
        }
        return TemplateResponse(request, "admin/core/account/nft_custody.html", context)

    def api_view(self, request):
        home = _api_home_account()
        if request.method == "POST":
            form = TelethonApiForm(request.POST)
            if form.is_valid():
                api_id = (form.cleaned_data.get("api_id") or "").strip()
                api_hash = (form.cleaned_data.get("api_hash") or "").strip()
                if not home:
                    if not api_id or not api_hash:
                        messages.error(request, _("API ID and API hash are required"))
                    else:
                        home = Account.objects.create()
                        home.api_id = api_id
                        home.set_api_hash(api_hash)
                        home.save()
                        messages.success(request, _("API credentials saved"))
                        return HttpResponseRedirect(reverse("admin:core_account_api"))
                else:
                    if api_id:
                        home.api_id = api_id
                    if api_hash:
                        home.set_api_hash(api_hash)
                    if api_id or api_hash:
                        home.save()
                        messages.success(request, _("API credentials saved"))
                    else:
                        messages.info(request, _("No changes"))
                    return HttpResponseRedirect(reverse("admin:core_account_api"))
        else:
            form = TelethonApiForm()

        context = {
            **self.admin_site.each_context(request),
            "title": _("Configuration"),
            "opts": self.model._meta,
            "form": form,
            "hub_url": reverse("admin:core_account_hub"),
            "configured": bool(shared_telethon_api_credentials()[0] and shared_telethon_api_credentials()[1]),
        }
        return TemplateResponse(request, "admin/core/account/api.html", context)

    def _monitor_start(self, request, obj: Account):
        if not obj.has_credentials():
            messages.error(request, _("Set phone and API credentials first"))
            return HttpResponseRedirect(reverse("admin:core_account_monitor"))
        if not obj.is_authorized:
            messages.error(request, _("Authorize Telethon first (Auth), then start the monitor"))
            return HttpResponseRedirect(reverse("admin:core_account_monitor"))
        self._set_monitor_enabled(obj, True)
        messages.success(
            request,
            _("HUMO monitor enabled — listener starts within ~15s. Do not press Check while it runs."),
        )
        return HttpResponseRedirect(reverse("admin:core_account_monitor"))

    def _monitor_stop(self, request, obj: Account):
        self._set_monitor_enabled(obj, False)
        messages.success(
            request,
            _("HUMO monitor disabled — reconnect may take a few seconds to release the session"),
        )
        return HttpResponseRedirect(reverse("admin:core_account_monitor"))

    def _release_monitors_for_session(self, request, obj: Account) -> None:
        """Stop any running HUMO monitor that holds the same Telethon session file."""
        path = (obj.resolved_session_path() or "").strip()
        if not path:
            return
        stopped = False
        for row in Account.objects.filter(monitor_enabled=True).order_by("id"):
            try:
                other_path = (row.resolved_session_path() or "").strip()
            except Exception:  # noqa: BLE001
                continue
            if other_path == path:
                self._set_monitor_enabled(row, False)
                stopped = True
        if stopped:
            messages.info(
                request,
                _(
                    "Payment monitor stopped so Auth can use the Telethon session "
                    "(restart monitor after Auth if needed)."
                ),
            )

    def telethon_auth_view(self, request, object_id):
        obj = self.get_object(request, object_id)
        next_role = self._next_role(request)
        if obj is None:
            messages.error(request, _("Account not found"))
            return self._role_redirect(next_role)
        if not obj.has_credentials():
            messages.error(request, _("Fill phone and API credentials first"))
            return self._role_redirect(next_role)

        api_id, api_hash = self._telethon_creds(obj)
        is_password_step = request.POST.get("step") == "password"
        if request.method == "POST":
            form = TelethonPasswordForm(request.POST) if is_password_step else TelethonOTPForm(request.POST)
            if form.is_valid():
                try:
                    self._release_monitors_for_session(request, obj)
                    if is_password_step:
                        confirm_login_password(
                            phone=obj.phone,
                            api_id=api_id,
                            api_hash=api_hash,
                            session_path=obj.resolved_session_path(),
                            password=form.cleaned_data["password"],
                            account_id=obj.pk,
                        )
                    else:
                        confirm_login_code(
                            account_id=obj.pk,
                            phone=obj.phone,
                            api_id=api_id,
                            api_hash=api_hash,
                            session_path=obj.resolved_session_path(),
                            code=form.cleaned_data["code"],
                        )
                    obj.is_authorized = True
                    obj.session_path = obj.resolved_session_path()
                    obj.save(update_fields=["is_authorized", "session_path", "updated_at"])
                    self._refresh_identity(obj)
                    messages.success(request, _("Telethon authentication successful"))
                    return self._role_redirect(next_role)
                except SessionPasswordNeededError:
                    form = TelethonPasswordForm(initial={"step": "password", "next": next_role})
                    is_password_step = True
                    messages.warning(request, _("2FA password required"))
                except PhoneCodeInvalidError:
                    messages.error(request, _("Invalid login code"))
                except PhoneCodeExpiredError:
                    messages.error(request, _("Login code expired — start Auth again"))
                    return self._role_redirect(next_role)
                except FloodWaitError as exc:
                    messages.error(
                        request,
                        _("Too many attempts. Wait %(seconds)s seconds.") % {"seconds": exc.seconds},
                    )
                except TimeoutError as exc:
                    messages.error(
                        request,
                        _(
                            "Telethon session is busy (monitor/catalog). Wait ~20s and retry Auth, "
                            "or Stop the payment monitor first. (%(error)s)"
                        )
                        % {"error": exc},
                    )
                    return self._role_redirect(next_role)
                except Exception as exc:  # noqa: BLE001
                    messages.error(request, _("Auth failed: %(error)s") % {"error": exc})
        else:
            form = TelethonOTPForm(initial={"next": next_role})
            try:
                self._release_monitors_for_session(request, obj)
                send_login_code(
                    account_id=obj.pk,
                    phone=obj.phone,
                    api_id=api_id,
                    api_hash=api_hash,
                    session_path=obj.resolved_session_path(),
                )
                messages.info(
                    request,
                    _("Login code sent to %(phone)s") % {"phone": mask_phone(obj.phone)},
                )
            except PhoneNumberInvalidError:
                messages.error(request, _("Invalid phone number"))
                return self._role_redirect(next_role)
            except FloodWaitError as exc:
                messages.error(
                    request,
                    _("Too many attempts. Wait %(seconds)s seconds.") % {"seconds": exc.seconds},
                )
                return self._role_redirect(next_role)
            except TimeoutError as exc:
                messages.error(
                    request,
                    _(
                        "Telethon session is busy (monitor/catalog). Wait ~20s and retry Auth, "
                        "or Stop the payment monitor first. (%(error)s)"
                    )
                    % {"error": exc},
                )
                return self._role_redirect(next_role)
            except Exception as exc:  # noqa: BLE001
                messages.error(request, _("Could not send code: %(error)s") % {"error": exc})
                return self._role_redirect(next_role)

        admin_form = admin.helpers.AdminForm(form, [(None, {"fields": list(form.fields.keys())})], {})
        context = {
            **self.admin_site.each_context(request),
            "title": _("Enter 2FA password") if is_password_step else _("Enter login code"),
            "adminform": admin_form,
            "object_id": object_id,
            "original": obj,
            "is_popup": False,
            "media": self.media + admin_form.media,
            "inline_admin_formsets": [],
            "errors": admin.helpers.AdminErrorList(form, []),
            "app_label": self.model._meta.app_label,
            "opts": self.model._meta,
            "has_view_permission": True,
            "has_add_permission": False,
            "has_change_permission": True,
            "has_delete_permission": False,
            "has_editable_inline_admin_formsets": False,
            "add": False,
            "change": True,
            "save_as": False,
            "show_delete": False,
            "show_save_and_continue": False,
            "show_save_and_add_another": False,
        }
        return TemplateResponse(request, "admin/change_form.html", context)

    def telethon_check_view(self, request, object_id, next_role: str | None = None):
        obj = self.get_object(request, object_id)
        next_role = next_role or self._next_role(request)
        if obj is None:
            messages.error(request, _("Account not found"))
            return self._role_redirect(next_role)
        if obj.monitor_enabled:
            messages.info(
                request,
                _(
                    "Monitor is running — live Check skipped (Stop monitor to re-verify). "
                    "Authorized flag left unchanged."
                ),
            )
            return self._role_redirect(next_role)
        api_id, api_hash = self._telethon_creds(obj)
        ok = is_session_authorized(
            api_id=api_id,
            api_hash=api_hash,
            session_path=obj.resolved_session_path(),
            account_id=obj.pk,
        )
        if ok is True:
            obj.is_authorized = True
            obj.save(update_fields=["is_authorized", "updated_at"])
            self._refresh_identity(obj)
            messages.success(request, _("Session is authorized"))
        elif ok is False:
            obj.is_authorized = False
            obj.save(update_fields=["is_authorized", "updated_at"])
            messages.warning(request, _("Session is not authorized — run Auth"))
        else:
            messages.warning(
                request,
                _(
                    "Could not verify session right now (busy or temporary error). "
                    "Authorized flag left unchanged."
                ),
            )
        return self._role_redirect(next_role)

    def telethon_logout_view(self, request, object_id, next_role: str | None = None):
        obj = self.get_object(request, object_id)
        next_role = next_role or self._next_role(request)
        if obj is None:
            messages.error(request, _("Account not found"))
            return self._role_redirect(next_role)
        if obj.monitor_enabled:
            self._set_monitor_enabled(obj, False)
        api_id, api_hash = self._telethon_creds(obj)
        logout_session(
            api_id=api_id,
            api_hash=api_hash,
            session_path=obj.resolved_session_path(),
            account_id=obj.pk,
        )
        obj.is_authorized = False
        obj.save(update_fields=["is_authorized", "updated_at"])
        messages.success(request, _("Logged out (monitor stopped)"))
        return self._role_redirect(next_role)
