import logging
from decimal import Decimal

from django.conf import settings
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.core.exceptions import ValidationError
from django import forms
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
from unfold.decorators import action
from unfold.widgets import (
    UnfoldAdminPasswordWidget,
    UnfoldAdminSelectWidget,
    UnfoldAdminTextInputWidget,
    UnfoldAdminTextareaWidget,
)

from .admin_badges import BrowseOnlyMixin, status_badge
from .admin_labels import apply_admin_model_labels
from .admin_site import admin_site
from .bot_docker import BotDockerError, remove_bot, restart_bot, start_bot, status, status_label
from .masking import mask_card_number, mask_phone, mask_ton_address
from .telethon_auth import (
    confirm_login_code,
    confirm_login_password,
    is_session_authorized,
    logout_session,
    send_login_code,
)
from .ton_addresses import address_choices, derive_addresses
from .models import (
    Account,
    AnalyticsEvent,
    AppConfigSingleton,
    Asset,
    BuyOrder,
    ClaimableReward,
    CryptoOperation,
    MediaAsset,
    OnChainTransfer,
    Payment,
    PaymentCard,
    PaymentEvent,
    ReferralLink,
    ReferralReward,
    RewardBalance,
    RewardLedgerEntry,
    StarsPackage,
    SubscriptionOrder,
    SubscriptionPlan,
    TaskDefinition,
    TreasuryLedgerEntry,
    User,
    UserSubscription,
    UserTaskProgress,
    Wallet,
    WalletLedgerEntry,
)
from .exceptions import ClientError
from .services import admin_mark_order_complete, admin_process_order, treasury_balance


logger = logging.getLogger(__name__)

apply_admin_model_labels(
    (
        Account,
        AnalyticsEvent,
        AppConfigSingleton,
        Asset,
        StarsPackage,
        BuyOrder,
        ClaimableReward,
        CryptoOperation,
        MediaAsset,
        OnChainTransfer,
        Payment,
        PaymentCard,
        PaymentEvent,
        ReferralLink,
        ReferralReward,
        RewardBalance,
        RewardLedgerEntry,
        SubscriptionOrder,
        SubscriptionPlan,
        TaskDefinition,
        TreasuryLedgerEntry,
        User,
        UserSubscription,
        UserTaskProgress,
        Wallet,
        WalletLedgerEntry,
    )
)


class SingletonAdminMixin:
    """Force add-or-change only — never show a list page."""

    def has_add_permission(self, request):
        return not self.model.objects.exists()

    def changelist_view(self, request, extra_context=None):
        obj = self.model.objects.order_by("pk").first()
        opts = self.model._meta
        if obj is not None:
            return HttpResponseRedirect(reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[obj.pk]))
        return HttpResponseRedirect(reverse(f"admin:{opts.app_label}_{opts.model_name}_add"))

    def response_add(self, request, obj, post_url_continue=None):
        opts = self.model._meta
        return HttpResponseRedirect(reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[obj.pk]))

    def response_change(self, request, obj):
        opts = self.model._meta
        return HttpResponseRedirect(reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[obj.pk]))


class AppConfigForm(forms.ModelForm):
    bot_token = forms.CharField(
        label=_("Bot token"),
        required=False,
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "off"}),
    )
    inpay_merchant_token = forms.CharField(
        label=_("inPAY merchant token"),
        required=False,
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "off"}),
    )
    inpay_webhook_secret = forms.CharField(
        label=_("inPAY webhook secret"),
        required=False,
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "off"}),
    )
    whop_api_key = forms.CharField(
        label=_("Whop API key"),
        required=False,
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "off"}),
    )
    whop_webhook_secret = forms.CharField(
        label=_("Whop webhook secret"),
        required=False,
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "off"}),
    )
    prime_secret1 = forms.CharField(
        label=_("PrimePayments secret 1"),
        required=False,
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "off"}),
    )
    prime_secret2 = forms.CharField(
        label=_("PrimePayments secret 2"),
        required=False,
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "off"}),
    )

    class Meta:
        model = AppConfigSingleton
        fields = (
            "buy_margin_percent",
            "support_url",
            "community_url",
            "maintenance_mode",
            "ops_alert_telegram_username",
            "order_notify_chat",
            "referral_enabled",
            "referral_referrer_percent",
            "referral_invitee_percent_1",
            "referral_invitee_percent_2",
            "referral_invitee_percent_3",
            "reward_withdraw_enabled",
            "pay_click_enabled",
            "pay_payme_enabled",
            "pay_whop_enabled",
            "pay_prime_enabled",
            "inpay_merchant_id",
            "whop_company_id",
            "prime_project_id",
        )

    _SECRET_SETTERS = (
        ("inpay_merchant_token", "set_inpay_merchant_token", "inpay_merchant_token"),
        ("inpay_webhook_secret", "set_inpay_webhook_secret", "inpay_webhook_secret"),
        ("whop_api_key", "set_whop_api_key", "whop_api_key"),
        ("whop_webhook_secret", "set_whop_webhook_secret", "whop_webhook_secret"),
        ("prime_secret1", "set_prime_secret1", "prime_secret1"),
        ("prime_secret2", "set_prime_secret2", "prime_secret2"),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["bot_token"].help_text = _(
            "Leave empty to keep existing token. Stored encrypted (Fernet) in the database. "
            "Username is auto-detected by bot."
        )
        self.fields["buy_margin_percent"].help_text = _(
            "Markup on top of the full Fragment USDT cost. 3 means +3%."
        )
        self.fields["ops_alert_telegram_username"].help_text = _(
            "Without @. This person receives bot alerts (order failures, etc.). "
            "They must open the bot once (/start). Changing the username immediately "
            "stops alerts to the previous person — only the current username is used."
        )
        self.fields["order_notify_chat"].help_text = _(
            "Group or channel for successful-order messages. Add the bot, make it an "
            "admin with permission to post, then paste @username, -100… id, or t.me link. "
            "Use Verify after saving. Notifications stay off until verification succeeds."
        )
        secret_help = _("Leave empty to keep existing value. Stored encrypted in the database.")
        for field_name, _setter, prop_name in self._SECRET_SETTERS:
            self.fields[field_name].help_text = secret_help
            if self.instance and self.instance.pk and getattr(self.instance, prop_name, ""):
                self.fields[field_name].widget.attrs["placeholder"] = "•••••••• (set)"
        if self.instance and self.instance.pk and self.instance.bot_token:
            self.fields["bot_token"].widget.attrs["placeholder"] = "•••••••• (set)"

    def clean_buy_margin_percent(self):
        value = int(self.cleaned_data.get("buy_margin_percent") or 0)
        if value < 0 or value > 100:
            raise ValidationError(_("Margin must be between 0 and 100 (3 = 3%)."))
        return value

    def _clean_referral_percent(self, field: str):
        value = self.cleaned_data.get(field)
        if value is None:
            return value
        value = Decimal(value)
        if value < 0 or value > 50:
            raise ValidationError(_("Referral percent must be between 0 and 50."))
        return value

    def clean_referral_referrer_percent(self):
        return self._clean_referral_percent("referral_referrer_percent")

    def clean_referral_invitee_percent_1(self):
        return self._clean_referral_percent("referral_invitee_percent_1")

    def clean_referral_invitee_percent_2(self):
        return self._clean_referral_percent("referral_invitee_percent_2")

    def clean_referral_invitee_percent_3(self):
        return self._clean_referral_percent("referral_invitee_percent_3")

    def clean_ops_alert_telegram_username(self):
        from .ops_alerts import normalize_ops_alert_username

        return normalize_ops_alert_username(self.cleaned_data.get("ops_alert_telegram_username"))

    def clean_order_notify_chat(self):
        from .order_notify import normalize_order_notify_chat

        return normalize_order_notify_chat(self.cleaned_data.get("order_notify_chat"))

    def save(self, commit=True):
        from .ops_alerts import clear_ops_alert_binding, normalize_ops_alert_username
        from .order_notify import clear_order_notify_binding, normalize_order_notify_chat

        obj = super().save(commit=False)
        token = (self.cleaned_data.get("bot_token") or "").strip()
        previous = None
        if obj.pk:
            previous = AppConfigSingleton.objects.filter(pk=obj.pk).first()
        if token:
            obj.set_bot_token(token)
        for field_name, setter_name, _prop in self._SECRET_SETTERS:
            value = (self.cleaned_data.get(field_name) or "").strip()
            if value:
                getattr(obj, setter_name)(value)
        token_changed = previous is None or (
            previous is not None and previous.bot_token_encrypted != obj.bot_token_encrypted
        )
        if token_changed:
            obj.bump_version()

        new_alert = normalize_ops_alert_username(obj.ops_alert_telegram_username)
        obj.ops_alert_telegram_username = new_alert
        prev_alert = normalize_ops_alert_username(
            previous.ops_alert_telegram_username if previous else ""
        )
        if new_alert != prev_alert:
            # Drop cached chat id so we never keep messaging a previous recipient.
            clear_ops_alert_binding(obj)

        new_chat = normalize_order_notify_chat(obj.order_notify_chat)
        obj.order_notify_chat = new_chat
        prev_chat = normalize_order_notify_chat(previous.order_notify_chat if previous else "")
        if new_chat != prev_chat:
            clear_order_notify_binding(obj)

        if commit:
            obj.save()
        return obj


@admin.register(AppConfigSingleton, site=admin_site)
class AppConfigAdmin(SingletonAdminMixin, UnfoldModelAdmin):
    form = AppConfigForm
    list_display = (
        "singleton_key",
        "bot_username_display",
        "ops_alert_telegram_username",
        "bot_container_running",
        "maintenance_mode",
        "config_version",
        "updated_at",
    )
    readonly_fields = (
        "bot_username",
        "ops_alert_binding_status",
        "order_notify_status_display",
        "config_version",
        "updated_at",
        "bot_container_status",
    )
    # Changelist actions (onyxcs) + detail buttons for convenience.
    actions = ("action_start_bot", "action_stop_bot", "action_restart_bot", "action_bot_status")
    actions_detail = ["bot_start", "bot_stop", "bot_restart", "bot_status", "verify_order_chat"]

    fieldsets = (
        (
            _("Telegram bot"),
            {
                "fields": ("bot_token", "bot_username", "bot_container_status"),
            },
        ),
        (
            _("Ops alerts"),
            {
                "fields": ("ops_alert_telegram_username", "ops_alert_binding_status"),
                "description": _(
                    "Alerts (e.g. failed orders) are sent by the bot only to the username "
                    "saved here. Change it anytime — previous usernames stop receiving alerts."
                ),
            },
        ),
        (
            _("Order notifications"),
            {
                "fields": ("order_notify_chat", "order_notify_status_display"),
                "description": _(
                    "Successful completed orders are posted here in Russian (Tashkent time). "
                    "The bot must be an administrator with permission to post. "
                    "Save the chat, then click Verify order chat."
                ),
            },
        ),
        (_("Pricing"), {"fields": ("buy_margin_percent",)}),
        (
            _("Payment methods"),
            {
                "fields": (
                    "pay_click_enabled",
                    "pay_payme_enabled",
                    "pay_whop_enabled",
                    "pay_prime_enabled",
                    "inpay_merchant_id",
                    "inpay_merchant_token",
                    "inpay_webhook_secret",
                    "whop_company_id",
                    "whop_api_key",
                    "whop_webhook_secret",
                    "prime_project_id",
                    "prime_secret1",
                    "prime_secret2",
                ),
                "description": _(
                    "P2P (UZ card) stays available whenever a Payment Card is configured. "
                    "Click / Payme / Whop / Prime need the toggle ON and credentials "
                    "(admin fields or environment variables)."
                ),
            },
        ),
        (
            _("Referral rewards"),
            {
                "fields": (
                    "referral_enabled",
                    "referral_referrer_percent",
                    "referral_invitee_percent_1",
                    "referral_invitee_percent_2",
                    "referral_invitee_percent_3",
                    "reward_withdraw_enabled",
                ),
                "description": _(
                    "Percents are of purchased Stars. For Premium buys, "
                    "amount_usdt_charged is converted to a Stars equivalent. "
                    "Invitee bonuses apply only to the first 3 completed buys. "
                    "Withdraw min/max follow the STARS asset buy limits."
                ),
            },
        ),
        (_("Links & maintenance"), {"fields": ("support_url", "community_url", "maintenance_mode")}),
        (_("Meta"), {"fields": ("config_version", "updated_at"), "classes": ("collapse",)}),
    )

    def get_fieldsets(self, request, obj=None):
        fieldsets = list(super().get_fieldsets(request, obj))
        has_username = bool(obj and (obj.bot_username or "").strip())
        if has_username:
            return fieldsets
        out = []
        for title, opts in fieldsets:
            fields = tuple(f for f in opts.get("fields", ()) if f != "bot_username")
            out.append((title, {**opts, "fields": fields}))
        return out

    def get_actions_detail(self, request, object_id):
        obj = self.get_object(request, object_id)
        if not obj or not (obj.bot_token or "").strip():
            return []
        return super().get_actions_detail(request, object_id)

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description=_("Bot username"), empty_value="")
    def bot_username_display(self, obj=None):
        return (obj.bot_username or "").strip() if obj else ""

    @admin.display(description=_("Ops alert binding"))
    def ops_alert_binding_status(self, obj=None):
        if obj is None:
            return "—"
        from .ops_alerts import normalize_ops_alert_username

        username = normalize_ops_alert_username(obj.ops_alert_telegram_username)
        if not username:
            return _("Not set — alerts disabled")
        bound_for = normalize_ops_alert_username(obj.ops_alert_resolved_for)
        if obj.ops_alert_telegram_id and bound_for == username:
            return _("Bound: @%(user)s → %(id)s") % {
                "user": username,
                "id": obj.ops_alert_telegram_id,
            }
        return _("Waiting for @%(user)s to /start the bot (or public getChat)") % {"user": username}

    @admin.display(description=_("Order notify status"))
    def order_notify_status_display(self, obj=None):
        if obj is None:
            return "—"
        chat = (obj.order_notify_chat or "").strip()
        status = (obj.order_notify_status or "").strip()
        if not chat:
            return _("Not set — order notifications disabled")
        if status:
            return status
        return _("Not verified — click Verify order chat")

    @admin.display(description=_("Bot container"), boolean=True)
    def bot_container_running(self, obj=None):
        return status().running

    @admin.display(description=_("Bot status"))
    def bot_container_status(self, obj=None):
        return status_label()

    def _set_bot_enabled(self, enabled: bool) -> AppConfigSingleton:
        obj = AppConfigSingleton.objects.order_by("id").first()
        if obj is None:
            obj = AppConfigSingleton.objects.create()
        if obj.bot_enabled != enabled:
            obj.bot_enabled = enabled
            obj.bump_version()
            obj.save(update_fields=["bot_enabled", "config_version", "updated_at"])
        return obj

    def save_model(self, request, obj, form, change):
        previous = None
        if obj.pk:
            previous = AppConfigSingleton.objects.filter(pk=obj.pk).first()
        super().save_model(request, obj, form, change)
        try:
            if not (obj.bot_token or "").strip():
                if obj.bot_enabled:
                    obj.bot_enabled = False
                    obj.save(update_fields=["bot_enabled", "updated_at"])
                remove_bot()
                if (obj.bot_username or "").strip():
                    obj.bot_username = ""
                    obj.save(update_fields=["bot_username", "updated_at"])
                from .order_notify import clear_order_notify_binding

                if (obj.order_notify_chat or "").strip() or obj.order_notify_chat_id:
                    clear_order_notify_binding(obj)
                    obj.order_notify_status = "No bot token"
                    obj.save(
                        update_fields=[
                            "order_notify_chat_id",
                            "order_notify_resolved_for",
                            "order_notify_status",
                            "updated_at",
                        ]
                    )
                messages.warning(request, _("Bot token cleared — container removed."))
                return
            token_changed = previous and previous.bot_token_encrypted != obj.bot_token_encrypted
            if obj.is_runnable() and token_changed:
                restart_bot()
                messages.success(request, _("Bot container restarted with updated config."))
        except BotDockerError as exc:
            messages.error(request, _("Bot docker control failed: %(error)s") % {"error": exc})

        # Soft-verify order notify chat after save (never blocks Settings save).
        chat = (obj.order_notify_chat or "").strip()
        if chat and (obj.bot_token or "").strip():
            try:
                from .order_notify import verify_order_notify_chat

                result = verify_order_notify_chat(obj, persist=True)
                if result.get("ok"):
                    messages.success(
                        request,
                        _("Order notify chat verified: %(title)s")
                        % {"title": result.get("title") or result.get("chat_id")},
                    )
                else:
                    messages.warning(
                        request,
                        _("Order notify chat not ready: %(reason)s")
                        % {"reason": result.get("reason") or "—"},
                    )
            except Exception as exc:  # noqa: BLE001
                messages.warning(
                    request,
                    _("Order notify verify failed: %(error)s") % {"error": exc},
                )
        elif not chat:
            from .order_notify import clear_order_notify_binding

            clear_order_notify_binding(obj)
            obj.save(
                update_fields=[
                    "order_notify_chat_id",
                    "order_notify_resolved_for",
                    "order_notify_status",
                    "updated_at",
                ]
            )

    @admin.action(description=_("Start bot container"))
    def action_start_bot(self, request, queryset):
        try:
            self._set_bot_enabled(True)
            start_bot()
            messages.success(request, _("Bot start requested."))
        except BotDockerError as exc:
            messages.error(request, _("Bot docker control failed: %(error)s") % {"error": exc})

    @admin.action(description=_("Stop bot container"))
    def action_stop_bot(self, request, queryset):
        try:
            self._set_bot_enabled(False)
            remove_bot()
            messages.success(request, _("Bot stop requested."))
        except BotDockerError as exc:
            messages.error(request, _("Bot docker control failed: %(error)s") % {"error": exc})

    @admin.action(description=_("Restart bot container"))
    def action_restart_bot(self, request, queryset):
        try:
            self._set_bot_enabled(True)
            restart_bot()
            messages.success(request, _("Bot restart requested."))
        except BotDockerError as exc:
            messages.error(request, _("Bot docker control failed: %(error)s") % {"error": exc})

    @admin.action(description=_("Show bot container status"))
    def action_bot_status(self, request, queryset):
        messages.info(request, status_label())

    def _bot_change_redirect(self, object_id):
        # Never redirect to request.path — Unfold action URLs would loop forever.
        return HttpResponseRedirect(reverse("admin:core_appconfigsingleton_change", args=[object_id]))

    @action(description=_("Start bot"))
    def bot_start(self, request, object_id):
        try:
            obj = self.get_object(request, object_id)
            if not obj or not (obj.bot_token or "").strip():
                messages.error(request, _("Save a bot token first"))
            else:
                self._set_bot_enabled(True)
                start_bot()
                messages.success(request, _("Bot container start requested."))
        except BotDockerError as exc:
            messages.error(request, _("Bot docker control failed: %(error)s") % {"error": exc})
        return self._bot_change_redirect(object_id)

    @action(description=_("Stop bot"))
    def bot_stop(self, request, object_id):
        try:
            self._set_bot_enabled(False)
            remove_bot()
            messages.success(request, _("Bot container stop requested."))
        except BotDockerError as exc:
            messages.error(request, _("Bot docker control failed: %(error)s") % {"error": exc})
        return self._bot_change_redirect(object_id)

    @action(description=_("Restart bot"))
    def bot_restart(self, request, object_id):
        try:
            obj = self.get_object(request, object_id)
            if not obj or not (obj.bot_token or "").strip():
                messages.error(request, _("Save a bot token first"))
            else:
                self._set_bot_enabled(True)
                restart_bot()
                messages.success(request, _("Bot container restart requested."))
        except BotDockerError as exc:
            messages.error(request, _("Bot docker control failed: %(error)s") % {"error": exc})
        return self._bot_change_redirect(object_id)

    @action(description=_("Bot status"))
    def bot_status(self, request, object_id):
        messages.info(request, status_label())
        return self._bot_change_redirect(object_id)

    @action(description=_("Verify order chat"))
    def verify_order_chat(self, request, object_id):
        obj = self.get_object(request, object_id)
        if not obj:
            messages.error(request, _("Config not found"))
            return self._bot_change_redirect(object_id)
        if not (obj.bot_token or "").strip():
            messages.error(request, _("Save a bot token first"))
            return self._bot_change_redirect(object_id)
        if not (obj.order_notify_chat or "").strip():
            messages.error(request, _("Set an order notify chat first"))
            return self._bot_change_redirect(object_id)
        try:
            from .order_notify import verify_order_notify_chat

            result = verify_order_notify_chat(obj, persist=True)
            if result.get("ok"):
                messages.success(
                    request,
                    _("Order notify chat verified: %(title)s")
                    % {"title": result.get("title") or result.get("chat_id")},
                )
            else:
                messages.error(
                    request,
                    _("Order notify chat not ready: %(reason)s")
                    % {"reason": result.get("reason") or "—"},
                )
        except Exception as exc:  # noqa: BLE001
            messages.error(
                request,
                _("Order notify verify failed: %(error)s") % {"error": exc},
            )
        return self._bot_change_redirect(object_id)


@admin.register(User, site=admin_site)
class UserAdmin(DjangoUserAdmin, UnfoldModelAdmin):
    """Mostly read-only. Editable: blocked / active / staff. Superuser only via createsuperuser."""

    list_display = (
        "id",
        "username",
        "telegram_id",
        "telegram_username",
        "telegram_first_name",
        "telegram_last_name",
        "locale",
        "preferred_currency",
        "is_blocked",
        "is_active",
        "is_staff",
        "date_joined",
    )
    list_filter = ("is_blocked", "is_active", "is_staff", "locale", "preferred_currency")
    search_fields = (
        "username",
        "telegram_id",
        "telegram_username",
        "telegram_first_name",
        "telegram_last_name",
    )
    ordering = ("-id",)
    filter_horizontal = ()
    readonly_fields = (
        "username",
        "telegram_id",
        "telegram_username",
        "telegram_first_name",
        "telegram_last_name",
        "locale",
        "timezone",
        "preferred_currency",
        "date_joined",
        "last_login",
    )
    fieldsets = (
        (
            _("Login"),
            {
                "fields": ("username",),
            },
        ),
        (
            _("Telegram profile"),
            {
                "fields": (
                    "telegram_id",
                    "telegram_username",
                    "telegram_first_name",
                    "telegram_last_name",
                ),
            },
        ),
        (_("Preferences"), {"fields": ("locale", "timezone", "preferred_currency")}),
        (
            _("Access"),
            {
                "fields": ("is_blocked", "is_active", "is_staff"),
            },
        ),
        (_("Dates"), {"fields": ("last_login", "date_joined")}),
    )
    actions_detail = ["adjust_reward", "manage_subscription"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        # Belt-and-suspenders: never expose privilege fields DjangoUserAdmin may inject.
        for name in ("is_superuser", "groups", "user_permissions", "password"):
            form.base_fields.pop(name, None)
        return form

    def save_model(self, request, obj, form, change):
        if change and obj.pk:
            previous = User.objects.filter(pk=obj.pk).only("is_superuser").first()
            if previous is not None:
                # Keep existing superuser bit; admin UI cannot grant/revoke it.
                obj.is_superuser = previous.is_superuser
        else:
            obj.is_superuser = False
        super().save_model(request, obj, form, change)

    def _user_change_redirect(self, obj):
        return HttpResponseRedirect(reverse("admin:core_user_change", args=[obj.pk]))

    @action(description=_("Adjust reward balance"))
    def adjust_reward(self, request, object_id):
        """Detail action that *is* the form page."""
        obj = self.get_object(request, object_id)
        if obj is None:
            messages.error(request, _("User not found"))
            return HttpResponseRedirect(reverse("admin:core_user_changelist"))
        if not self.has_change_permission(request, obj):
            messages.error(request, _("Permission denied"))
            return self._user_change_redirect(obj)

        from .rewards import REWARD_ASSET, admin_adjust_reward_balance, get_or_create_reward_balance

        bal = get_or_create_reward_balance(obj)
        available = Decimal(bal.available)

        if request.method == "POST":
            form = AdminRewardAdjustForm(request.POST)
            if form.is_valid():
                direction = form.cleaned_data["direction"]
                amount = form.cleaned_data["amount"]
                note = form.cleaned_data.get("note") or ""
                entry_type = (
                    RewardLedgerEntry.CREDIT
                    if direction == "increase"
                    else RewardLedgerEntry.DEBIT
                )
                try:
                    entry = admin_adjust_reward_balance(
                        user=obj,
                        entry_type=entry_type,
                        amount=amount,
                        note=note,
                        admin_username=getattr(request.user, "username", "") or "",
                    )
                    bal.refresh_from_db()
                    verb = _("increased") if entry.entry_type == RewardLedgerEntry.CREDIT else _("decreased")
                    messages.success(
                        request,
                        _(
                            "Reward balance %(verb)s by %(amount)s %(asset)s. "
                            "Available now: %(available)s %(asset)s."
                        )
                        % {
                            "verb": verb,
                            "amount": amount,
                            "asset": REWARD_ASSET,
                            "available": bal.available,
                        },
                    )
                    return self._user_change_redirect(obj)
                except ClientError as exc:
                    messages.error(request, exc.client_message)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("admin_reward_adjust_failed user=%s", obj.pk)
                    messages.error(request, _("Adjustment failed: %(error)s") % {"error": exc})
        else:
            form = AdminRewardAdjustForm(
                initial={
                    "available": f"{available.normalize()} {REWARD_ASSET}",
                    "direction": "increase",
                }
            )

        form.fields["available"].initial = f"{available.normalize()} {REWARD_ASSET}"

        admin_form = admin.helpers.AdminForm(form, [(None, {"fields": list(form.fields.keys())})], {})
        context = {
            **self.admin_site.each_context(request),
            "title": _("Adjust reward balance — %(user)s") % {"user": obj},
            "adminform": admin_form,
            "object_id": object_id,
            "original": obj,
            "form_url": "",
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

    @action(description=_("Manage subscription"))
    def manage_subscription(self, request, object_id):
        """Grant or revoke a subscription plan (no payment)."""
        obj = self.get_object(request, object_id)
        if obj is None:
            messages.error(request, _("User not found"))
            return HttpResponseRedirect(reverse("admin:core_user_changelist"))
        if not self.has_change_permission(request, obj):
            messages.error(request, _("Permission denied"))
            return self._user_change_redirect(obj)

        from .subscriptions import (
            admin_grant_subscription,
            admin_revoke_subscription,
            get_active_subscription,
        )

        active = get_active_subscription(obj)
        if active and active.plan_id:
            current_label = (
                f"{active.plan.title} (−{active.plan.discount_percent}%) "
                f"· until {active.ends_at:%Y-%m-%d %H:%M %Z}"
            )
        else:
            current_label = str(_("None"))

        if request.method == "POST":
            form = AdminSubscriptionManageForm(request.POST)
            if form.is_valid():
                direction = form.cleaned_data["direction"]
                note = form.cleaned_data.get("note") or ""
                admin_username = getattr(request.user, "username", "") or ""
                try:
                    if direction == "grant":
                        plan = form.cleaned_data.get("plan")
                        if plan is None:
                            form.add_error("plan", _("Select a plan to grant."))
                        else:
                            sub = admin_grant_subscription(
                                user=obj,
                                plan_code=plan.code,
                                note=note,
                                admin_username=admin_username,
                            )
                            messages.success(
                                request,
                                _("Granted %(plan)s until %(ends)s.")
                                % {
                                    "plan": sub.plan.title,
                                    "ends": sub.ends_at.strftime("%Y-%m-%d %H:%M"),
                                },
                            )
                            return self._user_change_redirect(obj)
                    else:
                        sub = admin_revoke_subscription(
                            user=obj,
                            note=note,
                            admin_username=admin_username,
                        )
                        plan_title = sub.plan.title if sub.plan_id else _("subscription")
                        messages.success(
                            request,
                            _("Revoked %(plan)s.") % {"plan": plan_title},
                        )
                        return self._user_change_redirect(obj)
                except ClientError as exc:
                    messages.error(request, exc.client_message)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("admin_subscription_manage_failed user=%s", obj.pk)
                    messages.error(request, _("Subscription update failed: %(error)s") % {"error": exc})
        else:
            form = AdminSubscriptionManageForm(
                initial={
                    "current": current_label,
                    "direction": "revoke" if active else "grant",
                }
            )

        form.fields["current"].initial = current_label

        admin_form = admin.helpers.AdminForm(form, [(None, {"fields": list(form.fields.keys())})], {})
        context = {
            **self.admin_site.each_context(request),
            "title": _("Manage subscription — %(user)s") % {"user": obj},
            "adminform": admin_form,
            "object_id": object_id,
            "original": obj,
            "form_url": "",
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


class AdminRewardAdjustForm(forms.Form):
    available = forms.CharField(
        label=_("Current balance"),
        required=False,
        disabled=True,
        widget=UnfoldAdminTextInputWidget(),
    )
    direction = forms.ChoiceField(
        label=_("Action"),
        choices=(
            ("increase", _("Increase")),
            ("decrease", _("Decrease")),
        ),
        widget=UnfoldAdminSelectWidget(),
    )
    amount = forms.DecimalField(
        label=_("Amount (STARS)"),
        min_value=Decimal("1"),
        max_digits=28,
        decimal_places=0,
        widget=UnfoldAdminTextInputWidget(attrs={"autocomplete": "off", "inputmode": "numeric"}),
        help_text=_("Whole Stars only."),
    )
    note = forms.CharField(
        label=_("Note"),
        required=False,
        max_length=200,
        widget=UnfoldAdminTextareaWidget(attrs={"rows": 2, "autocomplete": "off"}),
        help_text=_("Optional reason stored in the reward ledger."),
    )


class AdminSubscriptionManageForm(forms.Form):
    current = forms.CharField(
        label=_("Current subscription"),
        required=False,
        disabled=True,
        widget=UnfoldAdminTextInputWidget(),
    )
    direction = forms.ChoiceField(
        label=_("Action"),
        choices=(
            ("grant", _("Grant plan")),
            ("revoke", _("Revoke active")),
        ),
        widget=UnfoldAdminSelectWidget(),
    )
    plan = forms.ModelChoiceField(
        label=_("Plan"),
        queryset=SubscriptionPlan.objects.filter(is_enabled=True).order_by("sort_order", "id"),
        required=False,
        empty_label=_("— select plan —"),
        widget=UnfoldAdminSelectWidget(),
        help_text=_("Required when granting. Ignored when revoking."),
    )
    note = forms.CharField(
        label=_("Note"),
        required=False,
        max_length=200,
        widget=UnfoldAdminTextareaWidget(attrs={"rows": 2, "autocomplete": "off"}),
        help_text=_("Optional reason (logged for audit)."),
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("direction") == "grant" and not cleaned.get("plan"):
            self.add_error("plan", _("Select a plan to grant."))
        return cleaned


@admin.register(Asset, site=admin_site)
class AssetAdmin(UnfoldModelAdmin):
    list_display = ("symbol", "name", "chain", "is_enabled", "min_buy_amount", "max_buy_amount")
    list_filter = ("is_enabled", "chain")
    search_fields = ("symbol", "name", "contract_address")
    list_editable = ("is_enabled",)


@admin.register(StarsPackage, site=admin_site)
class StarsPackageAdmin(UnfoldModelAdmin):
    list_display = ("quantity", "sort_order", "is_enabled", "is_default", "updated_at")
    list_editable = ("sort_order", "is_enabled", "is_default")
    list_filter = ("is_enabled", "is_default")
    ordering = ("sort_order", "quantity")


@admin.register(BuyOrder, site=admin_site)
class BuyOrderAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "number",
        "user",
        "asset",
        "amount_crypto",
        "recipient",
        "amount_fiat",
        "fiat_currency",
        "colored_status",
        "dry_run",
        "created_at",
    )
    list_filter = ("status", "asset", "fiat_currency", "dry_run")
    search_fields = (
        "number",
        "id",
        "recipient",
        "destination_address",
        "user__telegram_id",
        "user__username",
        "payout_tx_hash",
    )
    actions_detail = ["order_process", "order_mark_complete"]
    readonly_fields = (
        "number",
        "id",
        "user",
        "asset",
        "amount_crypto",
        "recipient",
        "destination_address",
        "fiat_currency",
        "amount_fiat",
        "amount_usdt_cost",
        "amount_usdt_charged",
        "margin_percent",
        "subscription_discount_percent",
        "subscription_plan",
        "amount_fiat_before_discount",
        "stonfi_raw",
        "quote_expires_at",
        "paid_at",
        "completed_at",
        "failed_at",
        "failure_reason",
        "failure_code",
        "swap_tx_hash",
        "payout_tx_hash",
        "dry_run",
        "idempotency_key",
        "metadata",
        "created_at",
        "updated_at",
        "colored_status",
    )
    exclude = ("status",)
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "number",
                    "id",
                    "user",
                    "asset",
                    "colored_status",
                    "amount_crypto",
                    "recipient",
                    "destination_address",
                    "fiat_currency",
                    "amount_fiat",
                    "amount_usdt_cost",
                    "amount_usdt_charged",
                    "margin_percent",
                    "subscription_discount_percent",
                    "subscription_plan",
                    "amount_fiat_before_discount",
                    "dry_run",
                )
            },
        ),
        (
            _("Fragment quote snapshot"),
            {"fields": ("stonfi_raw",), "classes": ("collapse",)},
        ),
        (
            _("Timestamps / tx"),
            {
                "fields": (
                    "quote_expires_at",
                    "paid_at",
                    "completed_at",
                    "failed_at",
                    "failure_code",
                    "failure_reason",
                    "swap_tx_hash",
                    "payout_tx_hash",
                    "idempotency_key",
                    "metadata",
                    "created_at",
                    "updated_at",
                ),
                "classes": ("collapse",),
            },
        ),
    )

    @admin.display(description=_("Status"))
    def colored_status(self, obj):
        return status_badge(obj.status, label=obj.get_status_display())

    def get_actions_detail(self, request, object_id):
        obj = self.get_object(request, object_id)
        if not obj:
            return []
        if obj.status == BuyOrder.STATUS_COMPLETED:
            return []
        return super().get_actions_detail(request, object_id)

    def _order_change_redirect(self, object_id):
        return HttpResponseRedirect(reverse("admin:core_buyorder_change", args=[object_id]))

    @action(description=_("Process"))
    def order_process(self, request, object_id):
        """Mark paid (skip card scrape) and enqueue fulfill immediately."""
        try:
            result = admin_process_order(order_id=str(object_id))
            if result.get("already_done"):
                messages.info(request, _("Order already completed."))
            elif result.get("queued"):
                messages.success(
                    request,
                    _("Order queued for processing (no card payment required)."),
                )
            else:
                messages.success(request, _("Order processed."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_process_order failed order=%s", object_id)
            messages.error(request, _("Process failed: %(error)s") % {"error": exc})
        return self._order_change_redirect(object_id)

    @action(description=_("Mark as complete"))
    def order_mark_complete(self, request, object_id):
        """Force completed without fulfill — admin already sent Stars manually."""
        try:
            result = admin_mark_order_complete(order_id=str(object_id))
            if result.get("already_done"):
                messages.info(request, _("Order already completed."))
            else:
                messages.success(request, _("Order marked as completed."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_mark_order_complete failed order=%s", object_id)
            messages.error(
                request,
                _("Mark as complete failed: %(error)s") % {"error": exc},
            )
        return self._order_change_redirect(object_id)


class PaymentCardForm(forms.ModelForm):
    number = forms.CharField(
        label=_("Card number"),
        required=False,
        widget=UnfoldAdminTextInputWidget(attrs={"autocomplete": "off", "inputmode": "numeric"}),
    )

    class Meta:
        model = PaymentCard
        fields = ("first_name", "last_name")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Never prefill PAN into the input value — show mask only as placeholder.
        self.fields["number"].initial = ""
        inst = self.instance
        if inst and inst.pk and inst.number:
            self.fields["number"].widget.attrs["placeholder"] = mask_card_number(inst.number)
            self.fields["number"].help_text = _(
                "Stored encrypted. Leave empty to keep the current number."
            )

    def clean(self):
        cleaned = super().clean()
        typed = (cleaned.get("number") or "").strip()
        resolved = typed
        if not resolved and self.instance and self.instance.pk:
            resolved = (self.instance.number or "").strip()
        if not resolved:
            self.add_error("number", _("Card number is required"))
        # Keep field empty when user left it blank — do not echo plaintext back into the widget.
        cleaned["number"] = typed
        cleaned["_resolved_number"] = resolved
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)
        typed = (self.cleaned_data.get("number") or "").strip()
        if typed:
            obj.number = typed
        if commit:
            obj.save()
        return obj


@admin.register(PaymentCard, site=admin_site)
class PaymentCardAdmin(SingletonAdminMixin, UnfoldModelAdmin):
    """Singleton receiving card — changelist always redirects to add/change."""

    form = PaymentCardForm
    list_display = ("id", "holder_name_display", "number_masked", "updated_at")
    fields = ("number", "first_name", "last_name", "created_at", "updated_at")
    readonly_fields = ("created_at", "updated_at")

    @admin.display(description=_("Cardholder"))
    def holder_name_display(self, obj=None):
        return (obj.holder_name if obj else "") or "—"

    @admin.display(description=_("Card number"))
    def number_masked(self, obj=None):
        return mask_card_number(obj.number) if obj else ""


class AccountForm(forms.ModelForm):
    phone = forms.CharField(
        label=_("Phone"),
        required=False,
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "off"}),
    )
    api_id = forms.CharField(
        label=_("API ID"),
        required=False,
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "off"}),
    )
    api_hash = forms.CharField(
        label=_("API hash"),
        required=False,
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "off"}),
    )

    class Meta:
        model = Account
        fields = ("monitor_enabled",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        keep_enc = _("Stored encrypted. Leave empty to keep the current value.")
        # Never prefill secrets into inputs — list_display already shows masked phone.
        for name in ("phone", "api_id", "api_hash"):
            self.fields[name].initial = ""
        inst = self.instance
        if inst and inst.pk:
            if inst.phone:
                self.fields["phone"].widget.attrs["placeholder"] = "•••••••• (encrypted)"
                self.fields["phone"].help_text = keep_enc
            if inst.api_id:
                self.fields["api_id"].widget.attrs["placeholder"] = "•••••••• (encrypted)"
                self.fields["api_id"].help_text = keep_enc
            if inst.api_hash:
                self.fields["api_hash"].widget.attrs["placeholder"] = "•••••••• (encrypted)"
                self.fields["api_hash"].help_text = keep_enc

    def clean(self):
        cleaned = super().clean()
        inst = self.instance
        phone_typed = (cleaned.get("phone") or "").strip()
        api_id_typed = (cleaned.get("api_id") or "").strip()
        api_hash_typed = (cleaned.get("api_hash") or "").strip()
        phone = phone_typed or ((inst.phone or "").strip() if inst and inst.pk else "")
        api_id = api_id_typed or ((inst.api_id or "").strip() if inst and inst.pk else "")
        api_hash = api_hash_typed or (inst.api_hash if inst and inst.pk else "")
        if not phone:
            self.add_error("phone", _("Phone is required"))
        if not api_id:
            self.add_error("api_id", _("API ID is required"))
        if not api_hash:
            self.add_error("api_hash", _("API hash is required"))
        # Echo only what the user typed — never put stored plaintext back into widgets.
        cleaned["phone"] = phone_typed
        cleaned["api_id"] = api_id_typed
        cleaned["api_hash"] = api_hash_typed
        cleaned["_resolved_phone"] = phone
        cleaned["_resolved_api_id"] = api_id
        cleaned["_resolved_api_hash"] = api_hash
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)
        phone = (self.cleaned_data.get("phone") or "").strip()
        api_id = (self.cleaned_data.get("api_id") or "").strip()
        api_hash = (self.cleaned_data.get("api_hash") or "").strip()
        if phone:
            obj.phone = phone
        if api_id:
            obj.api_id = api_id
        if api_hash:
            obj.set_api_hash(api_hash)
        if commit:
            obj.save()
        return obj


class TelethonOTPForm(forms.Form):
    code = forms.CharField(
        label=_("Login code"),
        max_length=16,
        widget=UnfoldAdminTextInputWidget(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}),
    )
    step = forms.CharField(widget=forms.HiddenInput(), initial="otp", required=False)


class TelethonPasswordForm(forms.Form):
    password = forms.CharField(
        label=_("2FA password"),
        widget=UnfoldAdminPasswordWidget(render_value=False, attrs={"autocomplete": "current-password"}),
    )
    step = forms.CharField(widget=forms.HiddenInput(), initial="password", required=False)


@admin.register(Account, site=admin_site)
class AccountAdmin(SingletonAdminMixin, UnfoldModelAdmin):
    form = AccountForm
    list_display = ("id", "phone_masked", "api_id_masked", "is_authorized", "monitor_enabled", "updated_at")
    readonly_fields = ("is_authorized", "created_at", "updated_at")
    actions_detail = [
        "account_auth",
        "account_check",
        "account_logout",
        "monitor_start",
        "monitor_stop",
    ]
    fieldsets = (
        (
            _("Credentials"),
            {"fields": ("phone", "api_id", "api_hash", "is_authorized")},
        ),
        (
            _("HUMO monitor"),
            {
                "fields": ("monitor_enabled",),
                "description": _(
                    "Container always runs; enable here after Telethon Auth so it starts listening to @HUMOcardbot."
                ),
            },
        ),
        (_("Meta"), {"fields": ("created_at", "updated_at"), "classes": ("collapse",)}),
    )

    @admin.display(description=_("Phone"))
    def phone_masked(self, obj=None):
        return mask_phone(obj.phone) if obj else ""

    @admin.display(description=_("API ID"))
    def api_id_masked(self, obj=None):
        return "••••••••" if obj and obj.api_id else "—"

    def get_urls(self):
        urls = super().get_urls()
        custom = [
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

    def get_actions_detail(self, request, object_id):
        obj = self.get_object(request, object_id)
        if not obj or not obj.pk:
            return []
        allowed = {"monitor_stop"} if obj.monitor_enabled else {"monitor_start"}
        if obj.has_credentials():
            allowed.add("account_check")
            if obj.is_authorized:
                allowed.add("account_logout")
            else:
                allowed.add("account_auth")
        return [
            action
            for action in super().get_actions_detail(request, object_id)
            if action.path in allowed
        ]

    def _account_change_redirect(self, obj):
        return HttpResponseRedirect(reverse("admin:core_account_change", args=[obj.pk]))

    def _set_monitor_enabled(self, obj, enabled: bool) -> None:
        if obj.monitor_enabled != enabled:
            obj.monitor_enabled = enabled
            obj.save(update_fields=["monitor_enabled", "updated_at"])

    @action(description=_("Auth"))
    def account_auth(self, request, object_id):
        return HttpResponseRedirect(reverse("admin:core_account_telethon_auth", args=[object_id]))

    @action(description=_("Check"))
    def account_check(self, request, object_id):
        return self.telethon_check_view(request, object_id)

    @action(description=_("Logout"))
    def account_logout(self, request, object_id):
        return self.telethon_logout_view(request, object_id)

    @action(description=_("Start monitor"))
    def monitor_start(self, request, object_id):
        obj = self.get_object(request, object_id)
        if obj is None:
            messages.error(request, _("Account not found"))
            return HttpResponseRedirect(reverse("admin:core_account_changelist"))
        if not obj.has_credentials():
            messages.error(request, _("Fill phone, API ID and API hash first"))
            return self._account_change_redirect(obj)
        if not obj.is_authorized:
            messages.error(request, _("Authorize Telethon first (Auth), then start the monitor"))
            return self._account_change_redirect(obj)
        self._set_monitor_enabled(obj, True)
        messages.success(
            request,
            _("HUMO monitor enabled — listener starts within ~15s. Do not press Check while it runs."),
        )
        return self._account_change_redirect(obj)

    @action(description=_("Stop monitor"))
    def monitor_stop(self, request, object_id):
        obj = self.get_object(request, object_id)
        if obj is None:
            messages.error(request, _("Account not found"))
            return HttpResponseRedirect(reverse("admin:core_account_changelist"))
        self._set_monitor_enabled(obj, False)
        messages.success(
            request,
            _("HUMO monitor disabled — reconnect may take a few seconds to release the session"),
        )
        return self._account_change_redirect(obj)

    def telethon_auth_view(self, request, object_id):
        obj = self.get_object(request, object_id)
        if obj is None:
            messages.error(request, _("Account not found"))
            return HttpResponseRedirect(reverse("admin:core_account_changelist"))
        if not obj.has_credentials():
            messages.error(request, _("Fill phone, API ID and API hash first"))
            return self._account_change_redirect(obj)

        is_password_step = request.POST.get("step") == "password"
        if request.method == "POST":
            form = TelethonPasswordForm(request.POST) if is_password_step else TelethonOTPForm(request.POST)
            if form.is_valid():
                try:
                    if is_password_step:
                        confirm_login_password(
                            phone=obj.phone,
                            api_id=obj.api_id,
                            api_hash=obj.api_hash,
                            session_path=obj.resolved_session_path(),
                            password=form.cleaned_data["password"],
                        )
                    else:
                        confirm_login_code(
                            account_id=obj.pk,
                            phone=obj.phone,
                            api_id=obj.api_id,
                            api_hash=obj.api_hash,
                            session_path=obj.resolved_session_path(),
                            code=form.cleaned_data["code"],
                        )
                    obj.is_authorized = True
                    obj.session_path = obj.resolved_session_path()
                    obj.save(update_fields=["is_authorized", "session_path", "updated_at"])
                    messages.success(request, _("Telethon authentication successful"))
                    return self._account_change_redirect(obj)
                except SessionPasswordNeededError:
                    form = TelethonPasswordForm()
                    is_password_step = True
                    messages.warning(request, _("2FA password required"))
                except PhoneCodeInvalidError:
                    messages.error(request, _("Invalid login code"))
                except PhoneCodeExpiredError:
                    messages.error(request, _("Login code expired — start Auth again"))
                    return self._account_change_redirect(obj)
                except FloodWaitError as exc:
                    messages.error(
                        request,
                        _("Too many attempts. Wait %(seconds)s seconds.") % {"seconds": exc.seconds},
                    )
                except Exception as exc:  # noqa: BLE001
                    messages.error(request, _("Auth failed: %(error)s") % {"error": exc})
        else:
            form = TelethonOTPForm()
            try:
                # Auth needs exclusive session — stop monitor first if it was running.
                if obj.monitor_enabled:
                    self._set_monitor_enabled(obj, False)
                    messages.info(request, _("Monitor stopped so Auth can use the Telethon session"))
                send_login_code(
                    account_id=obj.pk,
                    phone=obj.phone,
                    api_id=obj.api_id,
                    api_hash=obj.api_hash,
                    session_path=obj.resolved_session_path(),
                )
                messages.info(
                    request,
                    _("Login code sent to %(phone)s") % {"phone": mask_phone(obj.phone)},
                )
            except PhoneNumberInvalidError:
                messages.error(request, _("Invalid phone number"))
                return self._account_change_redirect(obj)
            except FloodWaitError as exc:
                messages.error(
                    request,
                    _("Too many attempts. Wait %(seconds)s seconds.") % {"seconds": exc.seconds},
                )
                return self._account_change_redirect(obj)
            except Exception as exc:  # noqa: BLE001
                messages.error(request, _("Could not send code: %(error)s") % {"error": exc})
                return self._account_change_redirect(obj)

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

    def telethon_check_view(self, request, object_id):
        obj = self.get_object(request, object_id)
        if obj is None:
            messages.error(request, _("Account not found"))
            return HttpResponseRedirect(reverse("admin:core_account_changelist"))
        if obj.monitor_enabled:
            messages.info(
                request,
                _("Monitor is running — live Check skipped (Stop monitor to re-verify). "
                  "Authorized flag left unchanged."),
            )
            return self._account_change_redirect(obj)
        ok = is_session_authorized(
            api_id=obj.api_id,
            api_hash=obj.api_hash,
            session_path=obj.resolved_session_path(),
        )
        if ok is True:
            obj.is_authorized = True
            obj.save(update_fields=["is_authorized", "updated_at"])
            messages.success(request, _("Session is authorized"))
        elif ok is False:
            obj.is_authorized = False
            obj.save(update_fields=["is_authorized", "updated_at"])
            messages.warning(request, _("Session is not authorized — run Auth"))
        else:
            messages.warning(
                request,
                _("Could not verify session right now (busy or temporary error). "
                  "Authorized flag left unchanged."),
            )
        return self._account_change_redirect(obj)

    def telethon_logout_view(self, request, object_id):
        obj = self.get_object(request, object_id)
        if obj is None:
            messages.error(request, _("Account not found"))
            return HttpResponseRedirect(reverse("admin:core_account_changelist"))
        if obj.monitor_enabled:
            self._set_monitor_enabled(obj, False)
        logout_session(
            api_id=obj.api_id,
            api_hash=obj.api_hash,
            session_path=obj.resolved_session_path(),
        )
        obj.is_authorized = False
        obj.save(update_fields=["is_authorized", "updated_at"])
        messages.success(request, _("Logged out (monitor stopped)"))
        return self._account_change_redirect(obj)


class WalletForm(forms.ModelForm):
    mnemonic = forms.CharField(
        label=_("Mnemonic"),
        required=False,
        widget=UnfoldAdminTextareaWidget(attrs={"rows": 3, "autocomplete": "off"}),
        help_text=_("Tonkeeper-compatible seed phrase. Stored encrypted."),
    )
    address = forms.ChoiceField(
        label=_("Address"),
        required=False,
        choices=(),
        widget=UnfoldAdminSelectWidget(),
        help_text=_("Pick one address derived from the mnemonic."),
    )

    class Meta:
        model = Wallet
        fields = ("address", "swap_execution_enabled", "fragment_phone")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        posted = (self.data.get("mnemonic") or "").strip() if self.data else ""
        stored = self.instance.mnemonic if self.instance and self.instance.pk else ""
        mnemonic_for_choices = posted or stored
        if stored and not posted:
            self.fields["mnemonic"].widget.attrs["placeholder"] = "•••••••• (encrypted)"
            self.fields["mnemonic"].help_text = _("Leave empty to keep the current value.")
        self.fields["swap_execution_enabled"].help_text = _(
            "Kill-switch for live Fragment Stars purchases (USDT on TON). "
            "Turn off to block fulfillment (orders fail with LIVE_EXECUTION_REQUIRED; "
            "app enters maintenance). Requires wallet mnemonic + Fragment session cookies."
        )
        choices = address_choices(mnemonic_for_choices) if mnemonic_for_choices else []
        self.fields["address"].choices = choices
        if self.instance and self.instance.address:
            self.fields["address"].initial = self.instance.address
        elif choices:
            self.fields["address"].initial = choices[0][0]

    def clean(self):
        cleaned = super().clean()
        mnemonic = (cleaned.get("mnemonic") or "").strip()
        if not mnemonic and self.instance and self.instance.pk:
            mnemonic = self.instance.mnemonic
        if not mnemonic:
            raise ValidationError(_("Mnemonic is required"))
        derived = derive_addresses(mnemonic)
        if not derived:
            raise ValidationError(_("Could not derive addresses from this mnemonic"))
        by_address = {item.address: item.version for item in derived}
        address = (cleaned.get("address") or "").strip()
        if not address:
            address = derived[0].address
        if address not in by_address:
            raise ValidationError(_("Address must be one of the wallets derived from this mnemonic"))
        # Only persist a newly typed mnemonic; empty means keep existing.
        cleaned["mnemonic"] = (cleaned.get("mnemonic") or "").strip()
        cleaned["_resolved_mnemonic"] = mnemonic
        cleaned["address"] = address
        cleaned["_wallet_version"] = by_address[address]
        self.fields["address"].choices = [(item.address, item.label) for item in derived]
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)
        mnemonic = (self.cleaned_data.get("mnemonic") or "").strip()
        if mnemonic:
            obj.set_mnemonic(mnemonic)
        obj.address = (self.cleaned_data.get("address") or "").strip()
        obj.wallet_version = (self.cleaned_data.get("_wallet_version") or "").strip()
        if commit:
            obj.save()
        return obj


@admin.register(Wallet, site=admin_site)
class WalletAdmin(SingletonAdminMixin, UnfoldModelAdmin):
    form = WalletForm
    list_display = ("id", "address_masked", "wallet_version", "swap_execution_enabled", "updated_at")
    readonly_fields = (
        "wallet_version",
        "fragment_status",
        "fragment_authenticated_at",
        "created_at",
        "updated_at",
    )
    actions_detail = ["authenticate_fragment"]
    fieldsets = (
        (
            _("Fragment (fulfill provider)"),
            {
                "description": _(
                    "TON seed + Telegram phone authenticate against Fragment. "
                    "Purchases spend USDT on TON when funded, otherwise native TON "
                    "(same wallet balance shown as TON / native). "
                    "Set env TONAPI_KEY (tonconsole.com) or balances often show as 0."
                ),
                "fields": (
                    "swap_execution_enabled",
                    "fragment_phone",
                    "fragment_status",
                    "fragment_authenticated_at",
                ),
            },
        ),
        (
            _("TON wallet"),
            {
                "fields": ("mnemonic", "address", "wallet_version"),
            },
        ),
        (_("Meta"), {"fields": ("created_at", "updated_at"), "classes": ("collapse",)}),
    )

    @admin.display(description=_("Address"))
    def address_masked(self, obj=None):
        return mask_ton_address(obj.address) if obj else ""

    @admin.display(description=_("Fragment status"))
    def fragment_status(self, obj=None):
        from . import fragment_client

        if obj is None or not obj.mnemonic:
            return format_html(
                '<span style="color:#dc2626;">{}</span>',
                _("Wallet mnemonic is not set"),
            )
        cookies = obj.fragment_cookies
        if not cookies:
            return format_html(
                '<span style="color:#dc2626;">{}</span>',
                _("Not authenticated — use Authenticate action"),
            )
        try:
            from django.conf import settings as dj_settings

            balances = fragment_client.get_wallet_balances()
            tonapi = "ok" if (getattr(dj_settings, "TONAPI_KEY", "") or "").strip() else "MISSING"
            return format_html(
                "Session: <b>ok</b><br>USDT: <b>{}</b> · TON: <b>{}</b>"
                "<br>TonAPI key: <b>{}</b>",
                balances.get("balance_usdt"),
                balances.get("balance_gram") or balances.get("balance_ton"),
                tonapi,
            )
        except Exception as exc:  # noqa: BLE001
            return format_html(
                "Session cookies present<br><span style=\"color:#dc2626;\">{}</span>",
                str(exc)[:200],
            )

    @action(description=_("Authenticate Fragment"))
    def authenticate_fragment(self, request, object_id):
        from . import fragment_client

        wallet = Wallet.objects.filter(pk=object_id).first()
        phone = (wallet.fragment_phone if wallet else "") or ""
        if not phone.strip():
            messages.error(
                request,
                _("Set Fragment phone on the wallet first (Telegram confirmation flow)."),
            )
            return HttpResponseRedirect(reverse("admin:core_wallet_change", args=[object_id]))

        try:
            fragment_client.authenticate(phone=phone.strip())
            from .readiness import invalidate_readiness_cache

            invalidate_readiness_cache()
            messages.success(request, _("Fragment session authenticated."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("fragment_authenticate failed")
            messages.error(request, _("Authenticate failed: %(error)s") % {"error": exc})
        return HttpResponseRedirect(reverse("admin:core_wallet_change", args=[object_id]))


@admin.register(Payment, site=admin_site)
class PaymentAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "id",
        "order",
        "provider",
        "colored_status",
        "amount_to_pay",
        "payment_id",
        "card",
        "fiat_currency",
        "created_at",
    )
    list_filter = ("provider", "status", "fiat_currency")
    search_fields = ("id", "provider_ref", "order__id", "order__number", "amount_to_pay")

    @admin.display(description=_("Status"))
    def colored_status(self, obj):
        return status_badge(obj.status, label=obj.get_status_display())


@admin.register(PaymentEvent, site=admin_site)
class PaymentEventAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "id",
        "matched",
        "parsed_amount",
        "parsed_card_last4",
        "payment",
        "telegram_message_id",
        "created_at",
    )
    list_filter = ("matched", "source")
    search_fields = ("raw_text", "parsed_card_last4", "telegram_message_id")


@admin.register(OnChainTransfer, site=admin_site)
class OnChainTransferAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("id", "order", "kind", "colored_status", "asset_symbol", "amount", "tx_hash", "created_at")
    list_filter = ("kind", "status", "asset_symbol")
    search_fields = ("tx_hash", "order__id", "order__number", "to_address")

    @admin.display(description=_("Status"))
    def colored_status(self, obj):
        return status_badge(obj.status, label=obj.get_status_display())


@admin.register(TreasuryLedgerEntry, site=admin_site)
class TreasuryLedgerAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("id", "entry_type", "asset_symbol", "amount", "reason", "balance_after", "created_at")
    list_filter = ("entry_type", "asset_symbol", "reason")
    search_fields = ("idempotency_key", "reason")
    change_list_template = "admin/core/treasuryledgerentry/change_list.html"

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["treasury_balance"] = str(treasury_balance("USDT"))
        return super().changelist_view(request, extra_context=extra_context)


@admin.register(WalletLedgerEntry, site=admin_site)
class WalletLedgerAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("id", "user", "entry_type", "asset_symbol", "amount", "reason", "created_at")
    list_filter = ("entry_type", "asset_symbol", "reason")
    search_fields = ("idempotency_key", "user__telegram_id", "user__username")


@admin.register(ReferralLink, site=admin_site)
class ReferralLinkAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("code", "owner", "created_at")
    search_fields = ("code", "owner__telegram_id", "owner__username")


@admin.register(ReferralReward, site=admin_site)
class ReferralRewardAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "id",
        "kind",
        "stage",
        "beneficiary",
        "source_user",
        "order",
        "percent",
        "amount_stars",
        "created_at",
    )
    list_filter = ("kind", "stage")
    search_fields = (
        "idempotency_key",
        "beneficiary__telegram_id",
        "source_user__telegram_id",
        "order__id",
        "order__number",
    )


@admin.register(RewardBalance, site=admin_site)
class RewardBalanceAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("user", "asset_symbol", "available", "lifetime_earned", "lifetime_withdrawn", "updated_at")
    list_filter = ("asset_symbol",)
    search_fields = ("user__telegram_id", "user__username")
    date_hierarchy = "updated_at"


@admin.register(RewardLedgerEntry, site=admin_site)
class RewardLedgerAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("id", "user", "entry_type", "asset_symbol", "amount", "reason", "created_at")
    list_filter = ("entry_type", "asset_symbol", "reason")
    search_fields = ("idempotency_key", "user__telegram_id", "user__username")
    date_hierarchy = "created_at"


@admin.register(CryptoOperation, site=admin_site)
class CryptoOperationAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "number",
        "op_type",
        "status",
        "user",
        "asset_symbol",
        "amount",
        "provider",
        "destination_address",
        "external_id",
        "failure_code",
        "created_at",
    )
    list_filter = ("op_type", "status", "asset_symbol", "provider")
    search_fields = ("id", "number", "external_id", "user__telegram_id", "destination_address", "failure_code")
    date_hierarchy = "created_at"
    actions_detail = ["cancel_operation", "mark_complete"]

    def get_actions_detail(self, request, object_id):
        obj = self.get_object(request, object_id)
        if not obj:
            return []
        if obj.status == CryptoOperation.STATUS_COMPLETED:
            return []
        if obj.status in {CryptoOperation.STATUS_CANCELLED, CryptoOperation.STATUS_FAILED}:
            return []
        return super().get_actions_detail(request, object_id)

    def _crypto_op_redirect(self, object_id):
        opts = self.model._meta
        return HttpResponseRedirect(
            reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[object_id])
        )

    @action(description=_("Cancel (refund)"))
    def cancel_operation(self, request, object_id):
        """Cancel pending/submitting withdraw and return STARS to the user."""
        from .rewards import admin_cancel_crypto_operation

        try:
            result = admin_cancel_crypto_operation(operation_id=str(object_id))
            if result.get("already_done"):
                messages.info(request, _("Operation already cancelled."))
            else:
                messages.success(request, _("Operation cancelled — balance refunded."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_cancel_crypto_operation failed op=%s", object_id)
            messages.error(request, _("Cancel failed: %(error)s") % {"error": exc})
        return self._crypto_op_redirect(object_id)

    @action(description=_("Mark as complete"))
    def mark_complete(self, request, object_id):
        """Force completed — admin already sent STARS manually (no refund)."""
        from .rewards import admin_mark_crypto_operation_complete

        try:
            result = admin_mark_crypto_operation_complete(operation_id=str(object_id))
            if result.get("already_done"):
                messages.info(request, _("Operation already completed."))
            else:
                messages.success(request, _("Operation marked as completed."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_mark_crypto_operation_complete failed op=%s", object_id)
            messages.error(
                request,
                _("Mark as complete failed: %(error)s") % {"error": exc},
            )
        return self._crypto_op_redirect(object_id)


@admin.register(ClaimableReward, site=admin_site)
class ClaimableRewardAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("id", "user", "source_type", "amount", "asset_symbol", "status", "created_at", "claimed_at")
    list_filter = ("status", "source_type", "asset_symbol")
    search_fields = ("idempotency_key", "user__telegram_id", "title")


@admin.register(SubscriptionPlan, site=admin_site)
class SubscriptionPlanAdmin(UnfoldModelAdmin):
    list_display = ("code", "title", "discount_percent", "price_uzs", "duration_days", "is_enabled", "sort_order")
    list_editable = ("discount_percent", "price_uzs", "duration_days", "is_enabled", "sort_order")
    list_filter = ("is_enabled",)
    search_fields = ("code", "title", "description")
    ordering = ("sort_order", "id")
    fields = (
        "code",
        "title",
        "description",
        "discount_percent",
        "price_uzs",
        "duration_days",
        "is_enabled",
        "sort_order",
    )


@admin.register(SubscriptionOrder, site=admin_site)
class SubscriptionOrderAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("number", "user", "plan", "status", "amount_fiat", "paid_at", "created_at")
    list_filter = ("status",)
    search_fields = ("id", "number", "user__telegram_id", "idempotency_key")


@admin.register(UserSubscription, site=admin_site)
class UserSubscriptionAdmin(UnfoldModelAdmin):
    list_display = ("user", "plan", "status", "starts_at", "ends_at", "created_at")
    list_editable = ("status",)
    list_filter = ("status",)
    search_fields = ("user__telegram_id", "plan__code")
    autocomplete_fields = ("user", "plan")
    fields = (
        "user",
        "plan",
        "subscription_order",
        "status",
        "starts_at",
        "ends_at",
        "created_at",
        "updated_at",
    )
    readonly_fields = ("created_at", "updated_at")


@admin.register(TaskDefinition, site=admin_site)
class TaskDefinitionAdmin(UnfoldModelAdmin):
    list_display = (
        "code",
        "title",
        "cadence",
        "metric",
        "target_count",
        "reward_amount",
        "reward_asset",
        "is_enabled",
        "sort_order",
    )
    list_editable = ("target_count", "reward_amount", "is_enabled", "sort_order")
    list_filter = ("cadence", "metric", "is_enabled")
    search_fields = ("code", "title")
    ordering = ("sort_order", "id")
    fields = (
        "code",
        "title",
        "description",
        "cadence",
        "metric",
        "target_count",
        "reward_amount",
        "reward_asset",
        "is_enabled",
        "sort_order",
        "requires_proof",
        "metadata",
    )


@admin.register(UserTaskProgress, site=admin_site)
class UserTaskProgressAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("user", "definition", "period_key", "progress", "status", "completed_at", "claimed_at")
    list_filter = ("status", "definition__cadence", "definition__metric")
    search_fields = ("user__telegram_id", "definition__code", "period_key")


@admin.register(MediaAsset, site=admin_site)
class MediaAssetAdmin(UnfoldModelAdmin):
    list_display = ("id", "title", "kind", "is_validated", "created_at")
    list_filter = ("kind", "is_validated")
    search_fields = ("title", "sha256", "external_url")


@admin.register(AnalyticsEvent, site=admin_site)
class AnalyticsEventAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("id", "event_type", "user", "source", "path", "created_at")
    list_filter = ("source", "event_type")
    search_fields = ("event_type", "path", "session_id")
