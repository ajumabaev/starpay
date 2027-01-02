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
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin as UnfoldModelAdmin
from unfold.decorators import action
from unfold.widgets import (
    UnfoldAdminSelect2Widget,
    UnfoldAdminSelectWidget,
    UnfoldAdminTextInputWidget,
    UnfoldAdminTextareaWidget,
    UnfoldBooleanSwitchWidget,
)

from .admin_badges import BrowseOnlyMixin, ORDER_PRODUCT_TYPE_COLORS, status_badge
from .admin_user_avatar import admin_user_avatar_html
from .admin_labels import apply_admin_model_labels
from .admin_site import admin_site
from .admin_broadcasts import HiddenBroadcastAdminMixin
from .admin_widgets import (
    PremiumMonthsVolumeField,
    StarsVolumeMaxWidget,
    UzPhoneField,
)
from .phone_uz import format_uz_phone_national
from .deposit_gift_guide import sync_deposit_gift_guide_frames
from . import admin_shop_announcements  # noqa: F401 — registers ShopAnnouncementFrameAdmin
from .bot_docker import BotDockerError, remove_bot, restart_bot, start_bot, status, status_label
from .decimal_fmt import format_stars_amount, format_uzs_spaced, parse_uzs_amount
from .masking import mask_card_number, mask_ton_address
from .ton_addresses import address_choices, derive_addresses
from .models import (
    Account,
    ActionSnapshot,
    AnalyticsEvent,
    AppConfigSingleton,
    Asset,
    BuyOrder,
    ClaimableReward,
    CollectibleGiftListing,
    CollectibleMediaRevision,
    CryptoOperation,
    DepositGiftGuideFrame,
    GiftMediaRevision,
    MediaAsset,
    NftAsset,
    OnChainTransfer,
    Payment,
    PaymentCard,
    PaymentEvent,
    ReferralLink,
    ReferralReward,
    RewardBalance,
    RewardLedgerEntry,
    GiveawayTicketBalance,
    GiveawayTicketLedgerEntry,
    RiskAssessment,
    RiskEvent,
    StarsPackage,
    SpendGiftClaim,
    SpendGiftTier,
    ShopAnnouncementFrame,
    PrizeAward,
    PrizeContestWeek,
    PrizeSlotConfig,
    SubscriptionOrder,
    SubscriptionPlan,
    TaskDefinition,
    TelegramGift,
    TreasuryLedgerEntry,
    User,
    UserGift,
    UserNft,
    UserNftEvent,
    UserRiskProfile,
    UserSubscription,
    UserTaskProgress,
    Wallet,
    WalletLedgerEntry,
)
from .exceptions import ClientError
from .services import admin_cancel_order, admin_mark_order_complete, admin_process_order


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
        CollectibleGiftListing,
        CollectibleMediaRevision,
        CryptoOperation,
        DepositGiftGuideFrame,
        ShopAnnouncementFrame,
        GiftMediaRevision,
        MediaAsset,
        NftAsset,
        OnChainTransfer,
        Payment,
        PaymentCard,
        PaymentEvent,
        ReferralLink,
        ReferralReward,
        RewardBalance,
        RewardLedgerEntry,
        GiveawayTicketBalance,
        GiveawayTicketLedgerEntry,
        RiskAssessment,
        RiskEvent,
        ActionSnapshot,
        SubscriptionOrder,
        SubscriptionPlan,
        TaskDefinition,
        TelegramGift,
        PrizeAward,
        PrizeContestWeek,
        PrizeSlotConfig,
        TreasuryLedgerEntry,
        User,
        UserGift,
        UserNft,
        UserNftEvent,
        UserRiskProfile,
        UserSubscription,
        UserTaskProgress,
        Wallet,
        WalletLedgerEntry,
    )
)


def _usdt_balance_label(balances: dict) -> str:
    """USDT with its source — an unreadable balance must not look like a real zero."""
    source = str(balances.get("usdt_source") or "")
    if balances.get("usdt_reliable") is False:
        if source == "last_good":
            age_min = int(balances.get("usdt_age_sec") or 0) // 60
            return f"~{balances.get('balance_usdt')} (last good, {age_min} min ago — chain unreadable)"
        return "UNKNOWN (TonAPI/toncenter unreadable)"
    return f"{balances.get('balance_usdt')} ({source})" if source else str(balances.get("balance_usdt"))


def _usdt_gram_balance_text(*, usdt, gram) -> str:
    """Compact wallet balance line: ``10 USDT · 10 GRAM``."""
    usdt_text = "0" if usdt is None or usdt == "" else str(usdt)
    gram_text = "0" if gram is None or gram == "" else str(gram)
    return f"{usdt_text} USDT · {gram_text} GRAM"


def _format_discount_percent(value) -> str:
    """Readonly discount text: ``-5%`` / ``-1.5%``."""
    try:
        amount = Decimal(str(value if value is not None else 0))
    except Exception:  # noqa: BLE001
        return "-0%"
    amount = abs(amount)
    if amount == amount.to_integral_value():
        return f"-{int(amount)}%"
    text = format(amount, "f").rstrip("0").rstrip(".")
    return f"-{text or '0'}%"


def _giveaway_ticket_balance_text(user: User) -> str:
    from .giveaway_tickets import get_or_create_ticket_balance

    bal = get_or_create_ticket_balance(user)
    return _("%(available)s available · %(lifetime)s lifetime earned") % {
        "available": int(bal.available or 0),
        "lifetime": int(bal.lifetime_earned or 0),
    }


def _fragment_usdt_amount(balances: dict | None) -> str:
    if not balances:
        return "—"
    if balances.get("usdt_reliable") is False:
        source = str(balances.get("usdt_source") or "")
        if source == "last_good":
            return f"~{balances.get('balance_usdt')}"
        return "—"
    value = balances.get("balance_usdt")
    return "0" if value is None or value == "" else str(value)


def _unfold_action_name(action) -> str:
    """Resolve Unfold detail-action name (UnfoldAction.path / bound method)."""
    path = getattr(action, "path", None)
    if path:
        return str(path)
    method = getattr(action, "method", None)
    if method is not None:
        name = getattr(method, "__name__", "") or ""
        if name:
            return name
    name = getattr(action, "__name__", "") or ""
    if name:
        return name
    func = getattr(action, "func", None)
    return getattr(func, "__name__", "") or ""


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
        label=_("Token"),
        required=False,
        widget=UnfoldAdminTextInputWidget(
            attrs={"autocomplete": "off", "spellcheck": "false"},
        ),
    )

    class Meta:
        model = AppConfigSingleton
        fields = (
            "support_url",
            "community_url",
            "maintenance_mode",
            "ops_alert_telegram_username",
            "order_notify_chat",
            "giveaway_ticket_spend_uzs",
            "prize_leaderboard_enabled",
            "referral_prize_leaderboard_enabled",
            "referral_referrer_percent",
            "referral_invitee_percent_1",
            "referral_invitee_percent_2",
            "referral_invitee_percent_3",
            "reward_withdraw_enabled",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["bot_token"].help_text = ""
        # Never show the stored token; empty field + placeholder when one exists.
        self.fields["bot_token"].initial = ""
        if self.instance and self.instance.pk and self.instance.bot_token:
            self.fields["bot_token"].widget.attrs["placeholder"] = "••••••••••••••••••••"

        from .admin_link_choices import (
            community_url_choices,
            ops_alert_username_choices,
            order_notify_chat_choices,
            support_url_choices,
        )
        from .ops_alerts import normalize_ops_alert_username
        from .order_notify import normalize_order_notify_chat

        cfg = self.instance if self.instance and self.instance.pk else None
        current_support = (cfg.support_url or "").strip() if cfg else ""
        current_community = (cfg.community_url or "").strip() if cfg else ""
        current_notify = normalize_order_notify_chat(cfg.order_notify_chat if cfg else "")
        current_ops = normalize_ops_alert_username(cfg.ops_alert_telegram_username if cfg else "")
        self.fields["support_url"] = forms.ChoiceField(
            label=_("Support"),
            required=False,
            choices=support_url_choices(current=current_support),
            help_text="",
            widget=UnfoldAdminSelect2Widget,
        )
        self.fields["community_url"] = forms.ChoiceField(
            label=_("Community"),
            required=False,
            choices=community_url_choices(cfg=cfg),
            help_text="",
            widget=UnfoldAdminSelect2Widget,
        )
        self.fields["order_notify_chat"] = forms.ChoiceField(
            label=_("Chat"),
            required=False,
            choices=order_notify_chat_choices(cfg=cfg),
            help_text="",
            widget=UnfoldAdminSelect2Widget,
        )
        self.fields["ops_alert_telegram_username"] = forms.ChoiceField(
            label=_("Chat"),
            required=False,
            choices=ops_alert_username_choices(current=current_ops),
            help_text="",
            widget=UnfoldAdminSelect2Widget,
        )
        self.fields["giveaway_ticket_spend_uzs"] = SpacedUzsDecimalField(
            label=_("Ticket cost (UZS)"),
            required=False,
            min_value=Decimal("0"),
            decimal_places=2,
            max_digits=18,
            help_text="",
            widget=UnfoldAdminTextInputWidget(
                attrs={
                    "autocomplete": "off",
                    "inputmode": "decimal",
                    "data-starpay-uzs-format": "1",
                }
            ),
        )
        if "prize_leaderboard_enabled" in self.fields:
            self.fields["prize_leaderboard_enabled"].label = _("Prize leaderboard (buyers)")
            self.fields["prize_leaderboard_enabled"].help_text = ""
        if "referral_prize_leaderboard_enabled" in self.fields:
            self.fields["referral_prize_leaderboard_enabled"].label = _("Prize leaderboard (referrals)")
            self.fields["referral_prize_leaderboard_enabled"].help_text = ""
        if "reward_withdraw_enabled" in self.fields:
            self.fields["reward_withdraw_enabled"].label = _("Reward withdraw")
            self.fields["reward_withdraw_enabled"].help_text = ""
        for _ref_field in (
            "referral_referrer_percent",
            "referral_invitee_percent_1",
            "referral_invitee_percent_2",
            "referral_invitee_percent_3",
        ):
            if _ref_field in self.fields:
                self.fields[_ref_field].help_text = ""
        if not self.is_bound:
            self.fields["support_url"].initial = current_support
            self.fields["community_url"].initial = current_community
            self.fields["order_notify_chat"].initial = current_notify
            self.fields["ops_alert_telegram_username"].initial = current_ops
            if cfg is not None:
                self.fields["giveaway_ticket_spend_uzs"].initial = cfg.giveaway_ticket_spend_uzs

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

    class Media:
        js = ("core/js/admin_uzs_amount.js",)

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
        "bot_container_status",
        "bot_controls",
    )
    # Changelist bulk actions; detail URLs stay registered via actions_detail,
    # but top bar is empty — controls render inside the Telegram bot fieldset.
    actions = ("action_start_bot", "action_stop_bot", "action_restart_bot", "action_bot_status")
    actions_detail = [
        "bot_start",
        "bot_stop",
        "bot_restart",
        "bot_status",
    ]

    fieldsets = (
        (
            _("Telegram bot"),
            {
                "fields": ("bot_token", "bot_username", "bot_container_status", "bot_controls"),
            },
        ),
        (
            _("Ops alerts"),
            {
                "fields": ("ops_alert_telegram_username", "ops_alert_binding_status"),
            },
        ),
        (
            _("Proof"),
            {
                "fields": ("order_notify_chat", "order_notify_status_display"),
            },
        ),
        (
            _("Rewards"),
            {
                "fields": (
                    "prize_leaderboard_enabled",
                    "referral_prize_leaderboard_enabled",
                    "giveaway_ticket_spend_uzs",
                    "referral_referrer_percent",
                    "referral_invitee_percent_1",
                    "referral_invitee_percent_2",
                    "referral_invitee_percent_3",
                    "reward_withdraw_enabled",
                ),
            },
        ),
        (
            _("Configuration"),
            {
                "fields": (
                    "support_url",
                    "community_url",
                    "maintenance_mode",
                ),
            },
        ),
    )

    def get_fieldsets(self, request, obj=None):
        fieldsets = list(super().get_fieldsets(request, obj))
        has_username = bool(obj and (obj.bot_username or "").strip())
        has_token = bool(obj and (obj.bot_token or "").strip())
        hide = set()
        if not has_username:
            hide.add("bot_username")
        if not has_token:
            hide.add("bot_controls")
        if not hide:
            return fieldsets
        out = []
        for title, opts in fieldsets:
            fields = tuple(f for f in opts.get("fields", ()) if f not in hide)
            out.append((title, {**opts, "fields": fields}))
        return out

    def get_actions_detail(self, request, object_id):
        # Keep action methods registered for URLs; render buttons in bot_controls.
        del request, object_id
        return []

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description=_("Username"), empty_value="")
    def bot_username_display(self, obj=None):
        return (obj.bot_username or "").strip() if obj else ""

    @admin.display(description="")
    def bot_controls(self, obj=None):
        if not obj or not (obj.bot_token or "").strip():
            return "—"
        buttons = (
            ("bot_start", _("Start")),
            ("bot_stop", _("Stop")),
            ("bot_restart", _("Restart")),
            ("bot_status", _("Check")),
        )
        items = [
            (
                reverse(f"admin:core_appconfigsingleton_{action_name}", args=[obj.pk]),
                label,
            )
            for action_name, label in buttons
        ]
        return format_html(
            '<div class="flex flex-wrap gap-2">{}</div>',
            format_html_join(
                "",
                (
                    '<a href="{}" class="inline-flex items-center rounded-default '
                    "border border-base-200 bg-white px-3 py-2 text-sm "
                    "hover:text-primary-600 dark:border-base-700 dark:bg-base-900 "
                    'dark:hover:text-primary-500">{}</a>'
                ),
                items,
            ),
        )


    @admin.display(description=_("Status"))
    def ops_alert_binding_status(self, obj=None):
        if obj is None:
            return "—"
        from .ops_alerts import normalize_ops_alert_username

        username = normalize_ops_alert_username(obj.ops_alert_telegram_username)
        if not username:
            return status_badge("inactive", label=str(_("Inactive_f")))
        bound_for = normalize_ops_alert_username(obj.ops_alert_resolved_for)
        if obj.ops_alert_telegram_id and bound_for == username:
            return status_badge("active", label=str(_("Active_f")))
        # Username set but chat not bound yet (needs /start) — not live.
        return status_badge("inactive", label=str(_("Inactive_f")))

    @admin.display(description=_("Status"))
    def order_notify_status_display(self, obj=None):
        if obj is None:
            return "—"
        from .order_notify import order_notify_is_ok

        chat = (obj.order_notify_chat or "").strip()
        status = (obj.order_notify_status or "").strip()
        if not chat:
            return status_badge("inactive", label=str(_("Inactive")))
        if order_notify_is_ok(status):
            return status_badge("active", label=str(_("Active")))
        low = status.lower()
        if any(
            token in low
            for token in (
                "not in the chat",
                "kicked",
                "left",
                "blocked",
                "cannot check bot membership",
            )
        ):
            return status_badge("blocked", label=str(_("Blocked")))
        if not status:
            return status_badge("inactive", label=str(_("Inactive")))
        return status_badge("error", label=str(_("Error")))

    @admin.display(description=_("Bot container"), boolean=True)
    def bot_container_running(self, obj=None):
        return status().running

    @admin.display(description=_("Status"))
    def bot_container_status(self, obj=None):
        st = status()
        if not st.available:
            return status_badge("error", label=str(_("Docker unavailable")))
        if st.running:
            return status_badge("active", label=str(_("Running")))
        if st.exists:
            return status_badge("stopped", label=str(_("Stopped")))
        return status_badge("not_created", label=str(_("Not created")))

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
            from .models import BroadcastMessage
            from .order_system_broadcasts import system_broadcast_timing_help_text
            from .services import order_pending_ttl_minutes

            BroadcastMessage.objects.filter(system_group="order_system").update(
                schedule_notes=system_broadcast_timing_help_text(
                    ttl_minutes=order_pending_ttl_minutes(obj),
                ),
            )
        except Exception:  # noqa: BLE001
            pass
        # None = widget omitted from POST — keep existing frames (never wipe on accidental empty).
        guide_rows = form.cleaned_data.get("deposit_gift_guide_media", None)
        if guide_rows is not None:
            sync_deposit_gift_guide_frames(
                obj,
                guide_rows,
                uploaded_by=request.user if request.user.is_authenticated else None,
            )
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

        # Soft-verify order notify chat after save (silent — status badge only).
        chat = (obj.order_notify_chat or "").strip()
        if chat and (obj.bot_token or "").strip():
            try:
                from .order_notify import verify_order_notify_chat

                verify_order_notify_chat(obj, persist=True)
            except Exception:  # noqa: BLE001
                pass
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

    @action(description=_("Start"))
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

    @action(description=_("Stop"))
    def bot_stop(self, request, object_id):
        try:
            self._set_bot_enabled(False)
            remove_bot()
            messages.success(request, _("Bot container stop requested."))
        except BotDockerError as exc:
            messages.error(request, _("Bot docker control failed: %(error)s") % {"error": exc})
        return self._bot_change_redirect(object_id)

    @action(description=_("Restart"))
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

    @action(description=_("Check"))
    def bot_status(self, request, object_id):
        messages.info(request, status_label())
        return self._bot_change_redirect(object_id)

class PwaInstalledFilter(admin.SimpleListFilter):
    title = _("App installed")
    parameter_name = "pwa_installed"

    def lookups(self, request, model_admin):
        return (("yes", _("Yes")), ("no", _("No")))

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(pwa_installed_at__isnull=False)
        if self.value() == "no":
            return queryset.filter(pwa_installed_at__isnull=True)
        return queryset


@admin.register(User, site=admin_site)
class UserAdmin(DjangoUserAdmin, UnfoldModelAdmin):
    """Mostly read-only. Editable: blocked / active / staff. Superuser only via createsuperuser."""

    list_display = (
        "full_name_display",
        "telegram_username_display",
        "orders_count",
        "list_activity",
        "list_status",
    )
    list_display_links = ()
    list_select_related = ()
    list_filter = (
        "is_blocked",
        "money_ops_frozen",
        "is_active",
        "acquisition_source",
        "pwa_install_source",
        "pwa_install_platform",
        "last_client_channel",
        PwaInstalledFilter,
    )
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
        "profile_photo_display",
        "telegram_username_display",
        "telegram_first_name",
        "telegram_last_name",
        "theme_mode_display",
        "locale_display",
        "timezone",
        "preferred_currency",
        "date_joined",
        "last_login",
        "bot_blocked",
        "bot_blocked_at",
        "last_bot_interaction_at",
        "last_miniapp_at",
        "acquisition_source_display",
        "acquisition_source_at",
        "pwa_installed_at",
        "pwa_install_source",
        "pwa_install_platform",
        "last_client_channel",
        "last_client_channel_at",
        "last_pwa_at",
        "last_browser_at",
        "reward_balance_summary",
        "invitee_stages_summary",
        "referrer_earnings_summary",
        "tasks_progress_summary",
        "presence_activity",
        "presence_last_seen_at",
        "presence_source",
        "recent_sessions_html",
        "risk_summary_html",
        "risk_incentives_html",
        "risk_history_html",
        "risk_assessments_html",
        "risk_fingerprints_html",
    )
    fieldsets = (
        (
            _("Telegram profile"),
            {
                "fields": (
                    "profile_photo_display",
                    "telegram_username_display",
                    "telegram_first_name",
                    "telegram_last_name",
                ),
            },
        ),
        (
            _("Preferences"),
            {"fields": ("theme_mode_display", "locale_display", "timezone", "preferred_currency")},
        ),
        (
            _("Access"),
            {
                "fields": (
                    "is_blocked",
                    "account_frozen",
                    "is_active",
                ),
            },
        ),
        (
            _("Growth / rewards"),
            {
                "fields": (
                    "acquisition_source_display",
                    "pwa_installed_at",
                    "pwa_install_source",
                    "pwa_install_platform",
                    "last_client_channel",
                    "last_client_channel_at",
                    "last_pwa_at",
                    "last_miniapp_at",
                    "last_browser_at",
                    "reward_balance_summary",
                    "invitee_stages_summary",
                    "referrer_earnings_summary",
                    "tasks_progress_summary",
                ),
            },
        ),
        (
            _("Risk / limits"),
            {
                "fields": (
                    "risk_summary_html",
                    "risk_incentives_html",
                    "risk_history_html",
                    "risk_assessments_html",
                    "risk_fingerprints_html",
                ),
            },
        ),
        (
            _("Sessions"),
            {
                "fields": (
                    "presence_activity",
                    "presence_last_seen_at",
                    "presence_source",
                    "recent_sessions_html",
                ),
            },
        ),
        (_("Dates"), {
            "fields": (
                "last_login",
                "bot_blocked",
                "bot_blocked_at",
                "date_joined",
            ),
        }),
    )
    actions_detail = [
        "adjust_reward",
        "manage_subscription",
        "grant_nft_inventory",
        "clear_user_risk_hold",
        "reset_user_risk",
    ]
    change_form_template = "admin/core/user/change_form.html"

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        if obj is not None and getattr(obj, "is_superuser", False):
            return False
        return super().has_view_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        if obj is not None and getattr(obj, "is_superuser", False):
            return False
        return super().has_change_permission(request, obj)

    def get_fieldsets(self, request, obj=None):
        del request
        fieldsets = list(self.fieldsets)
        if obj is None or obj.bot_blocked_at:
            return fieldsets
        out = []
        for title, opts in fieldsets:
            fields = tuple(f for f in opts.get("fields", ()) if f != "bot_blocked_at")
            out.append((title, {**opts, "fields": fields}))
        return out

    def get_queryset(self, request):
        from django.db.models import Count

        # Superusers stay out of the clients list and detail (direct URL → 404).
        qs = super().get_queryset(request).filter(is_superuser=False)
        return qs.annotate(_orders_count=Count("buy_orders", distinct=True))

    def changelist_view(self, request, extra_context=None):
        from .presence import list_online

        self._online_user_ids = {int(row["user_id"]) for row in list_online(limit=1000)}
        return super().changelist_view(request, extra_context=extra_context)

    @admin.display(description=_("Orders"), ordering="_orders_count")
    def orders_count(self, obj: User):
        return int(getattr(obj, "_orders_count", 0) or 0)

    @admin.display(description=_("Activity"))
    def list_activity(self, obj: User):
        online_ids = getattr(self, "_online_user_ids", None)
        if online_ids is None:
            from .presence import is_online

            online = is_online(obj.pk)
        else:
            online = obj.pk in online_ids
        if online:
            return status_badge("online", label=str(_("Online")))
        return status_badge("offline", label=str(_("Offline")))

    @admin.display(description=_("Status"))
    def list_status(self, obj: User):
        if obj.is_blocked:
            return status_badge("blocked", label=str(_("Blocked")))
        if (
            bool(obj.money_ops_frozen)
            or bool(obj.reward_balance_frozen)
            or bool(obj.nft_inventory_frozen)
        ):
            return status_badge("frozen", label=str(_("Frozen")))
        if not obj.is_active:
            return status_badge("inactive", label=str(_("Inactive")))
        return status_badge("active", label=str(_("Active_f")))

    @admin.display(description=_("Username"), ordering="telegram_username")
    def telegram_username_display(self, obj: User | None = None):
        if obj is None:
            return "—"
        raw = (obj.telegram_username or "").strip().lstrip("@")
        if not raw:
            return "—"
        return format_html(
            '<a href="{}" target="_blank" rel="noopener noreferrer" '
            'class="text-primary-600 hover:underline dark:text-primary-500">{}</a>',
            f"https://t.me/{raw}",
            raw,
        )

    @admin.display(description=_("Profile photo"))
    def profile_photo_display(self, obj: User | None = None):
        if obj is None:
            return "—"
        return admin_user_avatar_html(obj, size=56)

    @admin.display(description=_("Language"), ordering="locale")
    def locale_display(self, obj: User | None = None):
        if obj is None:
            return "—"
        code = (obj.locale or "").strip().lower()[:2]
        labels = {
            "en": _("English"),
            "ru": _("Russian"),
            "uz": _("Uzbek"),
        }
        if code in labels:
            return str(labels[code])
        return code or "—"

    @admin.display(description=_("Theme"), ordering="theme_mode")
    def theme_mode_display(self, obj: User | None = None):
        if obj is None:
            return "—"
        labels = {
            User.THEME_SYSTEM: _("System"),
            User.THEME_LIGHT: _("Light"),
            User.THEME_DARK: _("Dark"),
        }
        return str(labels.get((obj.theme_mode or "").strip(), _("System")))

    @admin.display(description=_("Client"), ordering="telegram_first_name")
    def full_name_display(self, obj: User | None = None):
        if obj is None:
            return "—"
        full = f"{(obj.telegram_first_name or '').strip()} {(obj.telegram_last_name or '').strip()}".strip()
        label = full or "—"
        url = reverse("admin:core_user_change", args=[obj.pk])
        return format_html(
            '<div class="flex items-center gap-4">{}'
            '<a href="{}" class="text-font-default-light hover:underline dark:text-font-default-dark">{}</a>'
            "</div>",
            admin_user_avatar_html(obj, size=32),
            url,
            label,
        )

    @staticmethod
    def _user_admin_link(user: User | None) -> str:
        if user is None:
            return "—"
        label_parts = [f"#{user.pk}"]
        if user.telegram_username:
            label_parts.append(f"@{user.telegram_username}")
        elif user.telegram_id:
            label_parts.append(f"tg:{user.telegram_id}")
        label = " ".join(label_parts)
        url = reverse("admin:core_user_change", args=[user.pk])
        return format_html('<a href="{}">{}</a>', url, label)

    @staticmethod
    def _order_admin_link(order_id) -> str:
        if not order_id:
            return "—"
        url = reverse("admin:core_buyorder_change", args=[order_id])
        short = str(order_id)[:8]
        return format_html('<a href="{}">{}…</a>', url, short)

    @admin.display(description=_("Referred by"), ordering="referred_by")
    def referred_by_list(self, obj: User):
        ref = obj.referred_by
        if ref is None:
            return "—"
        if ref.telegram_username:
            return f"@{ref.telegram_username}"
        return f"#{ref.pk}"

    @admin.display(description=_("Acquisition source"), ordering="acquisition_source")
    def acquisition_source_list(self, obj: User):
        src = (obj.acquisition_source or "").strip()
        return src or "—"

    @admin.display(description=_("Acquisition source"))
    def acquisition_source_display(self, obj: User | None = None):
        if obj is None:
            return "—"
        ref = obj.referred_by
        if ref is not None:
            raw = (ref.telegram_username or "").strip().lstrip("@")
            label = raw if raw else f"#{ref.pk}"
            return format_html(
                '<a href="{}" class="text-primary-600 hover:underline dark:text-primary-500">{}</a>',
                reverse("admin:core_user_change", args=[ref.pk]),
                label,
            )
        src = (obj.acquisition_source or "").strip()
        return src or "—"

    @admin.display(description=_("Balance"))
    def reward_balance_summary(self, obj: User | None = None):
        if obj is None:
            return "—"
        from .admin_stars import stars_amount_html
        from .rewards import get_or_create_reward_balance

        bal = get_or_create_reward_balance(obj)
        tickets = _giveaway_ticket_balance_text(obj)
        return format_html(
            "<div>{}</div><div style='margin-top:4px;font-size:12px;opacity:.85'>"
            "<strong>{}</strong> {}</div>",
            stars_amount_html(bal.available),
            _("Giveaway tickets"),
            tickets,
        )

    @admin.display(description=_("Invitee stages (first 3 buys)"))
    def invitee_stages_summary(self, obj: User | None = None):
        if obj is None:
            return "—"
        rows = list(
            ReferralReward.objects.filter(
                source_user_id=obj.pk,
                kind=ReferralReward.KIND_INVITEE_STAGE,
            )
            .order_by("stage", "created_at")
            .select_related("order")[:3]
        )
        header = (
            _("Invitee (referred by someone)")
            if obj.referred_by_id
            else _("Not an invitee (no referred_by) — stage bonuses gated for future buys")
        )
        if not rows:
            return format_html("<div>{}</div><div>—</div>", header)
        body = format_html_join(
            "",
            "<div>stage {}: {}% → {} STARS · order {} · {}</div>",
            (
                (
                    row.stage or "?",
                    row.percent,
                    format_stars_amount(row.amount_stars),
                    mark_safe(self._order_admin_link(row.order_id)),
                    row.created_at.strftime("%Y-%m-%d %H:%M") if row.created_at else "",
                )
                for row in rows
            ),
        )
        return format_html("<div><strong>{}</strong></div>{}", header, body)

    @admin.display(description=_("Referrer earnings (from invitees)"))
    def referrer_earnings_summary(self, obj: User | None = None):
        if obj is None:
            return "—"
        from django.db.models import Sum

        qs = ReferralReward.objects.filter(
            beneficiary_id=obj.pk,
            kind=ReferralReward.KIND_REFERRER,
        )
        total = qs.aggregate(v=Sum("amount_stars"))["v"] or Decimal("0")
        recent = list(qs.order_by("-created_at").select_related("source_user")[:10])
        invitee_count = User.objects.filter(referred_by_id=obj.pk).count()
        head = format_html(
            "<div>invitees: <strong>{}</strong> · lifetime referrer earned: <strong>{}</strong> STARS</div>",
            invitee_count,
            format_stars_amount(total),
        )
        if not recent:
            return format_html("{}{}", head, format_html("<div>—</div>"))
        body = format_html_join(
            "",
            "<div>{} → {} STARS ({}%) · order {} · {}</div>",
            (
                (
                    mark_safe(self._user_admin_link(row.source_user)),
                    format_stars_amount(row.amount_stars),
                    row.percent,
                    mark_safe(self._order_admin_link(row.order_id)),
                    row.created_at.strftime("%Y-%m-%d %H:%M") if row.created_at else "",
                )
                for row in recent
            ),
        )
        return format_html("{}{}", head, body)

    @admin.display(description=_("Tasks progress"))
    def tasks_progress_summary(self, obj: User | None = None):
        if obj is None:
            return "—"
        rows = list(
            obj.task_progress.select_related("definition").order_by("-updated_at")[:30]
        )
        if not rows:
            return "—"
        return format_html_join(
            "",
            "<div><code>{}</code> · {} · progress {}</div>",
            (
                (
                    getattr(row.definition, "code", None) or row.definition_id,
                    row.status,
                    (
                        f"{row.progress}/{row.definition.target_count}"
                        if getattr(row.definition, "target_count", None) is not None
                        else str(row.progress)
                    ),
                )
                for row in rows
            ),
        )

    @admin.display(description=_("Risk profile / limits"))
    def risk_summary_html(self, obj: User | None = None):
        if obj is None:
            return "—"
        from decimal import Decimal

        from .risk.engine import get_or_create_risk_profile
        from .risk.features import get_live_daily_volume_uzs, get_live_daily_withdraw_stars
        from .risk.limits import effective_limits, trust_tier_for
        from .risk.personal import personal_limit_factor
        from .risk.stages import usage_stage

        profile = get_or_create_risk_profile(obj)
        caps = effective_limits(
            level=profile.risk_level or "LOW",
            profile=profile,
            score=int(profile.risk_score or 0),
        )
        tier = trust_tier_for(profile)
        used = get_live_daily_volume_uzs(obj.id)
        daily_cap = Decimal(str(caps.get("daily_volume_uzs") or 0))
        stage = usage_stage(used=used, amount=0, cap=daily_cap, reserved=True)
        wd_used = get_live_daily_withdraw_stars(obj.id)
        profile_url = reverse("admin:core_userriskprofile_change", args=[profile.pk])
        hold = "YES" if profile.risk_hold_active else "no"
        money_frozen = "YES" if getattr(obj, "money_ops_frozen", False) else "no"
        bonus_bp = int(getattr(profile, "limit_bonus_bp", 10000) or 10000)
        penalty_bp = int(getattr(profile, "limit_penalty_bp", 10000) or 10000)
        bonus_pct = (bonus_bp - 10000) / 100
        penalty_pct = (10000 - penalty_bp) / 100
        pf = personal_limit_factor(profile)
        return format_html(
            "<div>score: <strong>{}</strong> · level: <strong>{}</strong> · tier: {}</div>"
            "<div>money frozen: <strong>{}</strong> · risk hold: <strong>{}</strong> · rehab: {} · settles: {}</div>"
            "<div>daily used: {} / {} UZS · stage: <code>{}</code></div>"
            "<div>withdraw stars today: {} / {}</div>"
            "<div>order max {} · topup max {} · withdraw max {}★</div>"
            "<div>personal factor: <strong>{}</strong></div>"
            '<div><a href="{}">Open risk profile → clear hold</a></div>',
            int(profile.risk_score or 0),
            profile.risk_level or "—",
            tier,
            money_frozen,
            hold,
            "yes" if profile.rehab_required else "no",
            int(profile.successful_money_settles or 0),
            used,
            daily_cap,
            stage,
            wd_used,
            caps.get("daily_withdraw_stars") or 0,
            caps.get("max_order_uzs") or 0,
            caps.get("max_topup_uzs") or 0,
            caps.get("max_withdraw_stars") or 0,
            f"{pf} (bonus {bonus_bp}bp / {bonus_pct:+.1f}%, penalty {penalty_bp}bp / −{penalty_pct:.1f}%)",
            profile_url,
        )

    @admin.display(description=_("Limit incentives / penalties"))
    def risk_incentives_html(self, obj: User | None = None):
        if obj is None:
            return "—"
        from .risk.engine import get_or_create_risk_profile
        from .risk.personal import personal_limit_factor

        profile = get_or_create_risk_profile(obj)
        bonus_bp = int(getattr(profile, "limit_bonus_bp", 10000) or 10000)
        penalty_bp = int(getattr(profile, "limit_penalty_bp", 10000) or 10000)
        last = getattr(profile, "last_limit_adjust_on", None)
        pf = personal_limit_factor(profile)
        claimables = list(
            ClaimableReward.objects.filter(user_id=obj.pk)
            .order_by("-created_at")[:8]
        )
        claim_html = format_html("<div><em>{}</em></div>", _("No claimable rewards"))
        if claimables:
            claim_html = format_html_join(
                "",
                "<div>{} · {} · {} {} · {}</div>",
                (
                    (
                        row.status,
                        row.source_type,
                        format_stars_amount(row.amount),
                        row.asset_symbol or "STARS",
                        (row.title or "")[:40],
                    )
                    for row in claimables
                ),
            )
        bonus_pct = (bonus_bp - 10000) / 100
        penalty_pct = (10000 - penalty_bp) / 100
        return format_html(
            "<div><strong>{}</strong>: {} bp ({}%)</div>"
            "<div><strong>{}</strong>: {} bp (−{}%)</div>"
            "<div>net personal ceiling factor: <strong>{}</strong></div>"
            "<div>last adjust: {}</div>"
            "<div style='margin-top:8px'><strong>{}</strong></div>{}"
            "<div style='margin-top:8px'><strong>{}</strong></div>"
            "<div>available / lifetime — see Reward balance above; "
            "invitee/referrer — Growth section.</div>",
            _("Поощрение (bonus)"),
            bonus_bp,
            f"{bonus_pct:+.1f}",
            _("Штраф (penalty)"),
            penalty_bp,
            f"{penalty_pct:.1f}",
            pf,
            last or "—",
            _("Claimable rewards (recent)"),
            claim_html,
            _("Other incentives"),
        )

    @admin.display(description=_("Recent risk assessments"))
    def risk_assessments_html(self, obj: User | None = None):
        if obj is None:
            return "—"
        rows = list(
            RiskAssessment.objects.filter(user_id=obj.pk).order_by("-created_at")[:12]
        )
        if not rows:
            return format_html("<div>{}</div>", _("No risk assessments yet."))
        return format_html_join(
            "",
            "<div><code>{}</code> · {} · score {} · stage {} · {} · {} · {}</div>",
            (
                (
                    row.decision,
                    row.kind,
                    row.risk_score,
                    getattr(row, "limit_stage", None) or "—",
                    ",".join((getattr(row, "reason_codes", None) or [])[:4]) or "—",
                    (row.reason or "—")[:60],
                    row.created_at.strftime("%Y-%m-%d %H:%M") if row.created_at else "—",
                )
                for row in rows
            ),
        )

    @admin.display(description=_("Freeze / hold history"))
    def risk_history_html(self, obj: User | None = None):
        if obj is None:
            return "—"
        from django.utils.formats import localize

        rows = list(
            RiskEvent.objects.filter(user_id=obj.pk)
            .select_related("actor")
            .order_by("-created_at", "-id")[:20]
        )
        full_link = f"{reverse('admin:core_riskevent_changelist')}?user__id__exact={obj.pk}"
        if not rows:
            return format_html(
                "<div>{}</div><div><a href='{}'>{}</a></div>",
                _("No freezes, holds or blocks recorded."),
                full_link,
                _("Open risk history"),
            )
        body = format_html_join(
            "",
            "<div>{} · <a href='{}'><strong>{}</strong></a> · {} · <code>{}</code> · {}{}</div>",
            (
                (
                    localize(row.created_at.astimezone()),
                    reverse("admin:core_riskevent_change", args=[row.pk]),
                    row.get_event_type_display(),
                    row.source or "—",
                    row.code or "—",
                    (row.reason or "—")[:80],
                    f" · by {row.actor.username}" if row.actor_id and row.actor else "",
                )
                for row in rows
            ),
        )
        return format_html(
            "{}<div style='margin-top:6px'><a href='{}'>{}</a></div>",
            body,
            full_link,
            _("Open full risk history"),
        )

    @admin.display(description=_("Recent fingerprints / devices"))
    def risk_fingerprints_html(self, obj: User | None = None):
        if obj is None:
            return "—"
        rows = list(
            ActionSnapshot.objects.filter(user_id=obj.pk).order_by("-captured_at")[:10]
        )
        if not rows:
            return format_html("<div>{}</div>", _("No action snapshots yet."))
        return format_html_join(
            "",
            "<div><code>{}</code> · ip {} · device {} · sess {} · {}</div>",
            (
                (
                    row.kind,
                    row.client_ip or "—",
                    (row.device_id[:12] + "…") if row.device_id and len(row.device_id) > 12 else (row.device_id or "—"),
                    (getattr(row, "session_id", None) or "—")[:10],
                    row.captured_at.strftime("%Y-%m-%d %H:%M") if row.captured_at else "—",
                )
                for row in rows
            ),
        )

    @action(description=_("Clear account risk hold"), url_path="clear-user-risk-hold")
    def clear_user_risk_hold(self, request, object_id):
        from .risk.freeze import clear_account_risk_hold

        user = User.objects.filter(pk=object_id).first()
        if not user:
            messages.error(request, _("User not found"))
            return HttpResponseRedirect("../")
        result = clear_account_risk_hold(user, reason="Cleared by admin from user page")
        if result.get("cleared"):
            until = result.get("rehab_until_settles") or 0
            messages.success(
                request,
                _(
                    "Account risk hold cleared (rehab until %(until)s settles). "
                    "Unfreeze each frozen order/op separately if needed."
                )
                % {"until": until},
            )
        else:
            messages.warning(request, _("No active risk hold on this account"))
        return HttpResponseRedirect("../")

    @action(description=_("Reset risk (false positive)"), url_path="reset-user-risk")
    def reset_user_risk(self, request, object_id):
        from .risk.freeze import reset_risk_profile

        user = User.objects.filter(pk=object_id).first()
        if not user:
            messages.error(request, _("User not found"))
            return HttpResponseRedirect("../")
        reset_risk_profile(user, reason="Risk reset by admin from user page (false positive)")
        messages.success(
            request,
            _(
                "Risk reset: hold, rehab and limit penalty removed, score → 0. "
                "Frozen orders stay frozen — use Unfreeze + Process on each."
            ),
        )
        return HttpResponseRedirect("../")

    def _presence_snapshot(self, obj: User | None) -> dict:
        if obj is None:
            return {"activity": "—", "last_seen": "—", "source": "—"}
        cached = getattr(obj, "_admin_presence_snapshot", None)
        if isinstance(cached, dict):
            return cached

        from datetime import datetime, timezone as dt_timezone

        from django.utils.formats import localize

        from .presence import get_presence, is_online
        from .user_sessions import compute_session_stats

        online = is_online(obj.pk)
        info = get_presence(obj.pk) or {}
        stats = compute_session_stats(obj.pk)
        last_ts = info.get("last_seen_ts")
        last_label = "—"
        if last_ts:
            last_label = localize(
                datetime.fromtimestamp(float(last_ts), tz=dt_timezone.utc).astimezone()
            )
        elif stats.last_session_at:
            last_label = localize(stats.last_session_at.astimezone())
        if online:
            activity = status_badge("online", label=str(_("Online")))
        else:
            activity = status_badge("offline", label=str(_("Offline")))
        snapshot = {
            "activity": activity,
            "last_seen": last_label,
            "source": info.get("source") or "—",
        }
        setattr(obj, "_admin_presence_snapshot", snapshot)
        return snapshot

    @admin.display(description=_("Activity"))
    def presence_activity(self, obj: User | None = None):
        return self._presence_snapshot(obj)["activity"]

    @admin.display(description=_("Last seen at"))
    def presence_last_seen_at(self, obj: User | None = None):
        return self._presence_snapshot(obj)["last_seen"]

    @admin.display(description=_("Source"))
    def presence_source(self, obj: User | None = None):
        return self._presence_snapshot(obj)["source"]

    @admin.display(description=_("Recent sessions"))
    def recent_sessions_html(self, obj: User | None = None):
        if obj is None:
            return "—"
        from django.utils.formats import localize

        from .user_sessions import format_duration, rollup_user_sessions

        rows = rollup_user_sessions(obj.pk, limit=30)
        if not rows:
            return format_html("<div>{}</div>", _("No analytics sessions yet."))
        head = format_html(
            "<table style='width:100%;border-collapse:collapse;font-size:12px'>"
            "<thead><tr>"
            "<th style='text-align:left;padding:4px 6px'>{}</th>"
            "<th style='text-align:left;padding:4px 6px'>{}</th>"
            "<th style='text-align:left;padding:4px 6px'>{}</th>"
            "<th style='text-align:left;padding:4px 6px'>{}</th>"
            "<th style='text-align:left;padding:4px 6px'>{}</th>"
            "<th style='text-align:left;padding:4px 6px'>{}</th>"
            "</tr></thead><tbody>",
            _("Started"),
            _("Left"),
            _("Duration"),
            _("Views"),
            _("Beats"),
            _("Session"),
        )
        body = format_html_join(
            "",
            "<tr>"
            "<td style='padding:4px 6px;border-top:1px solid #3333'>{}</td>"
            "<td style='padding:4px 6px;border-top:1px solid #3333'>{}{}</td>"
            "<td style='padding:4px 6px;border-top:1px solid #3333'>{}</td>"
            "<td style='padding:4px 6px;border-top:1px solid #3333'>{}</td>"
            "<td style='padding:4px 6px;border-top:1px solid #3333'>{}</td>"
            "<td style='padding:4px 6px;border-top:1px solid #3333'><code>{}</code></td>"
            "</tr>",
            (
                (
                    localize(row.started_at.astimezone()),
                    localize(row.ended_at.astimezone()),
                    " ~" if row.ended_inferred else "",
                    format_duration(row.duration_seconds),
                    row.page_views,
                    row.heartbeats,
                    (row.session_id[:10] + "…") if len(row.session_id) > 12 else row.session_id,
                )
                for row in rows
            ),
        )
        return format_html("{}{}</tbody></table>", head, body)

    def get_form(self, request, obj=None, **kwargs):
        # account_frozen is form-only (not a User column) — strip before ModelForm factory.
        fields = kwargs.get("fields")
        if fields is not None:
            kwargs = {
                **kwargs,
                "fields": [name for name in fields if name != "account_frozen"],
            }
        form = super().get_form(request, obj, **kwargs)
        # Belt-and-suspenders: never expose privilege fields DjangoUserAdmin may inject.
        for name in ("is_superuser", "groups", "user_permissions", "password", "is_staff"):
            form.base_fields.pop(name, None)

        class UserAccessForm(form):
            account_frozen = forms.BooleanField(
                label=_("Frozen"),
                required=False,
                help_text="",
                widget=UnfoldBooleanSwitchWidget,
            )

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                inst = getattr(self, "instance", None)
                if inst is not None and getattr(inst, "pk", None):
                    self.fields["account_frozen"].initial = (
                        bool(inst.money_ops_frozen)
                        or bool(inst.reward_balance_frozen)
                        or bool(inst.nft_inventory_frozen)
                    )
                for name in ("is_blocked", "is_active", "account_frozen"):
                    field = self.fields.get(name)
                    if field is not None:
                        field.help_text = ""
                        if name == "account_frozen":
                            field.widget = UnfoldBooleanSwitchWidget()

            def save(self, commit=True):
                user_obj = super().save(commit=False)
                frozen = bool(self.cleaned_data.get("account_frozen"))
                user_obj.money_ops_frozen = frozen
                user_obj.reward_balance_frozen = frozen
                user_obj.nft_inventory_frozen = frozen
                if commit:
                    user_obj.save()
                    self.save_m2m()
                return user_obj

        return UserAccessForm

    def save_model(self, request, obj, form, change):
        from .risk.events import USER_FLAG_EVENTS, record_user_flag_changes

        # Keep freezes in sync when the combined checkbox is submitted.
        if form is not None and hasattr(form, "cleaned_data") and "account_frozen" in form.cleaned_data:
            frozen = bool(form.cleaned_data.get("account_frozen"))
            obj.money_ops_frozen = frozen
            obj.reward_balance_frozen = frozen
            obj.nft_inventory_frozen = frozen

        previous_frozen = False
        previous_flags: dict[str, bool] = {}
        if change and obj.pk:
            previous = (
                User.objects.filter(pk=obj.pk)
                .only("is_superuser", *USER_FLAG_EVENTS.keys())
                .first()
            )
            if previous is not None:
                # Keep existing superuser bit; admin UI cannot grant/revoke it.
                obj.is_superuser = previous.is_superuser
                previous_frozen = bool(previous.money_ops_frozen)
                previous_flags = {f: bool(getattr(previous, f, False)) for f in USER_FLAG_EVENTS}
        else:
            obj.is_superuser = False
            previous = None
        super().save_model(request, obj, form, change)
        if previous_flags:
            record_user_flag_changes(obj, previous_flags)
        previous_blocked = bool(previous_flags.get("is_blocked")) if previous_flags else False
        if change and (
            bool(obj.is_blocked) != previous_blocked
            or bool(obj.money_ops_frozen) != previous_frozen
        ):
            try:
                from .event_bus import schedule_ops_customer_changed

                schedule_ops_customer_changed(obj.pk)
            except Exception:
                logger.exception("ops_customer_changed_admin_failed user=%s", obj.pk)
        # Soft freeze newly armed: pin in-flight money subjects so beat cannot fulfill.
        if bool(obj.money_ops_frozen) and not previous_frozen:
            try:
                from .risk.freeze import freeze_active_money_ops_for_user

                stats = freeze_active_money_ops_for_user(
                    obj,
                    code="ACCOUNT_FROZEN",
                    reason="Account money operations frozen by admin",
                )
                if stats.get("orders") or stats.get("ops"):
                    messages.info(
                        request,
                        _(
                            "Froze %(orders)s in-flight order(s) and %(ops)s operation(s)."
                        )
                        % {
                            "orders": stats.get("orders") or 0,
                            "ops": stats.get("ops") or 0,
                        },
                    )
            except Exception as exc:  # noqa: BLE001
                logger.exception("freeze_active_money_ops_failed user=%s", obj.pk)
                messages.warning(
                    request,
                    _("Account frozen, but pinning in-flight ops failed: %(error)s")
                    % {"error": exc},
                )

    def _user_change_redirect(self, obj):
        return HttpResponseRedirect(reverse("admin:core_user_change", args=[obj.pk]))

    @action(description=_("Balance"))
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
        tickets_summary = _giveaway_ticket_balance_text(obj)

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
                            "amount": format_stars_amount(amount),
                            "asset": REWARD_ASSET,
                            "available": format_stars_amount(bal.available),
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
                    "available": f"{format_stars_amount(available)} {REWARD_ASSET}",
                    "giveaway_tickets": tickets_summary,
                    "direction": "increase",
                }
            )

        form.fields["available"].initial = f"{format_stars_amount(available)} {REWARD_ASSET}"
        form.fields["giveaway_tickets"].initial = tickets_summary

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

    @action(description=_("Grant NFT to user"))
    def grant_nft_inventory(self, request, object_id):
        """Manual custody NFT assignment (recovery / support)."""
        obj = self.get_object(request, object_id)
        if obj is None:
            messages.error(request, _("User not found"))
            return HttpResponseRedirect(reverse("admin:core_user_changelist"))
        if not self.has_change_permission(request, obj):
            messages.error(request, _("Permission denied"))
            return self._user_change_redirect(obj)

        from .nft_inventory_admin import admin_grant_nft_to_user

        admin_username = getattr(request.user, "username", "") or ""
        if request.method == "POST":
            form = AdminNftGrantForm(request.POST)
            if form.is_valid():
                try:
                    row = admin_grant_nft_to_user(
                        slug=form.cleaned_data["slug"],
                        to_user=obj,
                        admin_username=admin_username,
                        note=form.cleaned_data.get("note") or "",
                    )
                    messages.success(
                        request,
                        _("Granted NFT %(slug)s to user (status: %(status)s)")
                        % {"slug": row.asset.slug, "status": row.status},
                    )
                    return HttpResponseRedirect(
                        reverse("admin:core_usernft_change", args=[row.pk]),
                    )
                except ClientError as exc:
                    messages.error(request, exc.client_message)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("admin_grant_nft_failed user=%s", obj.pk)
                    messages.error(request, _("Grant failed: %(error)s") % {"error": exc})
        else:
            form = AdminNftGrantForm()

        admin_form = admin.helpers.AdminForm(form, [(None, {"fields": list(form.fields.keys())})], {})
        context = {
            **self.admin_site.each_context(request),
            "title": _("Grant NFT — %(user)s") % {"user": obj},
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

    @action(description=_("Subscription"))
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
            effective_subscription_snapshot,
            get_active_subscription,
        )

        active = get_active_subscription(obj)
        if active:
            snap = effective_subscription_snapshot(active)
            current_label = (
                f"{snap['title']} (−{snap['discount_percent']}%) "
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
        label=_("Current balance (STARS)"),
        required=False,
        disabled=True,
        widget=UnfoldAdminTextInputWidget(),
    )
    giveaway_tickets = forms.CharField(
        label=_("Giveaway tickets"),
        required=False,
        disabled=True,
        widget=UnfoldAdminTextInputWidget(),
        help_text=_("Read-only — adjust via Giveaway ticket balance in Configuration or user spend."),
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


class AdminNftGrantForm(forms.Form):
    slug = forms.CharField(
        label=_("NFT slug"),
        max_length=128,
        widget=UnfoldAdminTextInputWidget(attrs={"autocomplete": "off"}),
        help_text=_("Collectible slug (e.g. from Fragment / custody)."),
    )
    note = forms.CharField(
        label=_("Note"),
        required=False,
        max_length=500,
        widget=UnfoldAdminTextareaWidget(attrs={"rows": 2, "autocomplete": "off"}),
    )


class AdminNftTransferForm(forms.Form):
    target_user = forms.CharField(
        label=_("Target user"),
        max_length=128,
        required=False,
        widget=UnfoldAdminTextInputWidget(attrs={"autocomplete": "off"}),
        help_text=_("Telegram ID, internal user ID, or @username. Required if NFT has no owner."),
    )
    note = forms.CharField(
        label=_("Note"),
        required=False,
        max_length=500,
        widget=UnfoldAdminTextareaWidget(attrs={"rows": 2, "autocomplete": "off"}),
    )


class AdminNftForceListForm(forms.Form):
    price_stars = forms.IntegerField(
        label=_("List price (Stars)"),
        min_value=1,
        widget=UnfoldAdminTextInputWidget(attrs={"autocomplete": "off", "inputmode": "numeric"}),
    )
    note = forms.CharField(
        label=_("Note"),
        required=False,
        max_length=500,
        widget=UnfoldAdminTextareaWidget(attrs={"rows": 2, "autocomplete": "off"}),
    )


class AdminNftNoteForm(forms.Form):
    note = forms.CharField(
        label=_("Note"),
        required=False,
        max_length=500,
        widget=UnfoldAdminTextareaWidget(attrs={"rows": 2, "autocomplete": "off"}),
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


_ASSET_NAME_BY_SYMBOL = {
    "STARS": _("Stars"),
    "PREMIUM": _("Premium"),
    "GIFTS": _("Gifts"),
    "NFT": _("NFT"),
}
_ASSET_NAME_BY_LEGACY = {
    "telegram stars": _("Stars"),
    "telegram premium": _("Premium"),
    "telegram gifts": _("Gifts"),
    "telegram collectible nft": _("NFT"),
    "stars": _("Stars"),
    "premium": _("Premium"),
    "gifts": _("Gifts"),
    "nft": _("NFT"),
}


def asset_display_name(obj: Asset | None) -> str:
    if obj is None:
        return "—"
    mapped = _ASSET_NAME_BY_SYMBOL.get((obj.symbol or "").strip().upper())
    if mapped is not None:
        return str(mapped)
    legacy = _ASSET_NAME_BY_LEGACY.get((obj.name or "").strip().lower())
    if legacy is not None:
        return str(legacy)
    return (obj.name or "").strip() or (obj.symbol or "").strip() or "—"


class SpacedIntegerField(forms.IntegerField):
    """Integer field that shows ``1 000`` and accepts spaced input."""

    def prepare_value(self, value):
        if value in (None, ""):
            return value
        if isinstance(value, str) and any(ch in value for ch in (" ", "\u00a0")):
            return value
        try:
            return format_uzs_spaced(int(value))
        except (TypeError, ValueError, OverflowError):
            return value

    def to_python(self, value):
        if value in self.empty_values:
            return None
        try:
            parsed = parse_uzs_amount(value)
        except ValueError as exc:
            raise forms.ValidationError(self.error_messages["invalid"], code="invalid") from exc
        if parsed is None:
            return None
        if parsed != parsed.to_integral_value():
            raise forms.ValidationError(_("Enter a valid integer."), code="invalid")
        return super().to_python(int(parsed))


def _asset_uzs_input_widget() -> UnfoldAdminTextInputWidget:
    return UnfoldAdminTextInputWidget(
        attrs={
            "autocomplete": "off",
            "inputmode": "decimal",
            "data-starpay-uzs-format": "1",
        }
    )


def _asset_margin_input_widget() -> UnfoldAdminTextInputWidget:
    return UnfoldAdminTextInputWidget(
        attrs={"autocomplete": "off", "inputmode": "numeric"},
    )


_ASSET_PRICING_FIELD_NAMES = (
    "stars_uzs_per_star",
    "stars_volume_max_percent",
    "fragment_send_anonymous",
    "premium_uzs_price_1",
    "premium_uzs_price_3",
    "premium_uzs_price_6",
    "premium_uzs_price_12",
    "premium_volume_discounts",
    "buy_margin_percent_gifts",
    "buy_margin_percent_nft",
)


class AssetAdminForm(forms.ModelForm):
    """Asset bounds + AppConfig pricing extras (declared so admin fieldsets validate)."""

    min_buy_amount = SpacedIntegerField(
        label=_("Min amount"),
        min_value=0,
        widget=UnfoldAdminTextInputWidget(
            attrs={
                "autocomplete": "off",
                "inputmode": "numeric",
                "data-starpay-uzs-format": "1",
            }
        ),
    )
    max_buy_amount = SpacedIntegerField(
        label=_("Max amount"),
        min_value=0,
        widget=UnfoldAdminTextInputWidget(
            attrs={
                "autocomplete": "off",
                "inputmode": "numeric",
                "data-starpay-uzs-format": "1",
            }
        ),
    )
    # Declared extras (not Asset columns) — configured per product in __init__.
    stars_uzs_per_star = forms.DecimalField(required=False, min_value=Decimal("0"), decimal_places=2, max_digits=18)
    stars_volume_max_percent = forms.DecimalField(
        required=False, min_value=Decimal("0"), max_value=Decimal("50"), decimal_places=2
    )
    fragment_send_anonymous = forms.BooleanField(required=False, widget=UnfoldBooleanSwitchWidget)
    premium_uzs_price_1 = forms.DecimalField(required=False, min_value=Decimal("0"), decimal_places=2, max_digits=18)
    premium_uzs_price_3 = forms.DecimalField(required=False, min_value=Decimal("0"), decimal_places=2, max_digits=18)
    premium_uzs_price_6 = forms.DecimalField(required=False, min_value=Decimal("0"), decimal_places=2, max_digits=18)
    premium_uzs_price_12 = forms.DecimalField(required=False, min_value=Decimal("0"), decimal_places=2, max_digits=18)
    premium_volume_discounts = PremiumMonthsVolumeField(required=False, hint="")
    buy_margin_percent_gifts = forms.IntegerField(required=False, min_value=0, max_value=100)
    buy_margin_percent_nft = forms.IntegerField(required=False, min_value=0, max_value=100)

    class Meta:
        model = Asset
        fields = ("is_enabled", "min_buy_amount", "max_buy_amount")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        enabled = self.fields.get("is_enabled")
        if enabled is not None:
            enabled.label = _("Active_f")
            enabled.help_text = ""
        instance = getattr(self, "instance", None)
        if instance is not None and instance.pk:
            for field_name in ("min_buy_amount", "max_buy_amount"):
                raw = getattr(instance, field_name, None)
                if raw is None or raw == "":
                    continue
                try:
                    self.fields[field_name].initial = format_uzs_spaced(int(raw))
                except (TypeError, ValueError, OverflowError):
                    pass
            self._attach_pricing_fields(instance)
        else:
            for name in _ASSET_PRICING_FIELD_NAMES:
                self.fields.pop(name, None)

    def _attach_pricing_fields(self, asset: Asset) -> None:
        from .fx import get_usd_uzs_rate
        from .services import (
            PRODUCT_GIFTS,
            PRODUCT_NFT,
            PRODUCT_PREMIUM,
            PRODUCT_STARS,
            asset_product_type,
            get_or_create_app_config,
            list_stars_packages,
        )

        product = asset_product_type(asset)
        cfg = get_or_create_app_config()
        rate = get_usd_uzs_rate(cfg.usd_uzs_rate)
        if rate <= 0:
            rate = Decimal("12500")

        keep: set[str] = set()

        if product == PRODUCT_STARS:
            keep = {"stars_uzs_per_star", "stars_volume_max_percent", "fragment_send_anonymous"}
            uzs = Decimal(cfg.stars_uzs_per_star or 0)
            usd = Decimal(cfg.stars_usd_per_star or 0)
            if uzs <= 0 and usd > 0 and rate > 0:
                uzs = (usd * rate).quantize(Decimal("0.01"))
            self.fields["stars_uzs_per_star"] = SpacedUzsDecimalField(
                label=_("Price (UZS)"),
                required=True,
                min_value=Decimal("0.01"),
                decimal_places=2,
                max_digits=18,
                help_text="",
                widget=_asset_uzs_input_widget(),
            )
            self.fields["stars_volume_max_percent"].label = _("Max discount (%)")
            self.fields["stars_volume_max_percent"].help_text = ""
            self.fields["fragment_send_anonymous"].label = _("Send anonymously")
            self.fields["fragment_send_anonymous"].help_text = ""
            try:
                package_qtys = [int(p["quantity"]) for p in list_stars_packages()]
            except Exception:  # noqa: BLE001
                package_qtys = []
            self.fields["stars_volume_max_percent"].widget = StarsVolumeMaxWidget(
                package_quantities=package_qtys,
                hint="",
            )
            if not self.is_bound:
                self.initial["stars_uzs_per_star"] = format_uzs_spaced(uzs) if uzs > 0 else ""
                self.initial["stars_volume_max_percent"] = Decimal(cfg.stars_volume_max_percent or 0)
                self.initial["fragment_send_anonymous"] = bool(cfg.fragment_send_anonymous)

        elif product == PRODUCT_PREMIUM:
            keep = {
                "premium_uzs_price_1",
                "premium_uzs_price_3",
                "premium_uzs_price_6",
                "premium_uzs_price_12",
                "premium_volume_discounts",
                "fragment_send_anonymous",
            }
            for months, uzs_attr, usd_attr, label in (
                (1, "premium_uzs_price_1", "premium_usd_price_1", _("1 month (UZS)")),
                (3, "premium_uzs_price_3", "premium_usd_price_3", _("3 months (UZS)")),
                (6, "premium_uzs_price_6", "premium_usd_price_6", _("6 months (UZS)")),
                (12, "premium_uzs_price_12", "premium_usd_price_12", _("12 months (UZS)")),
            ):
                uzs = Decimal(getattr(cfg, uzs_attr, 0) or 0)
                usd = Decimal(getattr(cfg, usd_attr, 0) or 0)
                if uzs <= 0 and usd > 0 and rate > 0:
                    uzs = (usd * rate).quantize(Decimal("0.01"))
                field_name = f"premium_uzs_price_{months}"
                optional = months == 1
                self.fields[field_name] = SpacedUzsDecimalField(
                    label=label,
                    required=not optional,
                    min_value=Decimal("0") if optional else Decimal("0.01"),
                    decimal_places=2,
                    max_digits=18,
                    help_text="",
                    widget=_asset_uzs_input_widget(),
                )
                if not self.is_bound:
                    self.initial[field_name] = format_uzs_spaced(uzs) if uzs > 0 else ""
            self.fields["premium_volume_discounts"].label = _("Discount (%)")
            self.fields["premium_volume_discounts"].help_text = ""
            self.fields["fragment_send_anonymous"].label = _("Send anonymously")
            self.fields["fragment_send_anonymous"].help_text = ""
            if not self.is_bound:
                self.initial["premium_volume_discounts"] = cfg.premium_volume_discounts or []
                self.initial["fragment_send_anonymous"] = bool(cfg.fragment_send_anonymous)

        elif product == PRODUCT_GIFTS:
            keep = {"buy_margin_percent_gifts"}
            self.fields["buy_margin_percent_gifts"].label = _("Margin (%)")
            self.fields["buy_margin_percent_gifts"].help_text = ""
            self.fields["buy_margin_percent_gifts"].required = True
            self.fields["buy_margin_percent_gifts"].widget = _asset_margin_input_widget()
            if not self.is_bound:
                self.initial["buy_margin_percent_gifts"] = int(cfg.buy_margin_percent_gifts or 0)

        elif product == PRODUCT_NFT:
            keep = {"buy_margin_percent_nft"}
            self.fields["buy_margin_percent_nft"].label = _("Margin (%)")
            self.fields["buy_margin_percent_nft"].help_text = ""
            self.fields["buy_margin_percent_nft"].required = True
            self.fields["buy_margin_percent_nft"].widget = _asset_margin_input_widget()
            if not self.is_bound:
                self.initial["buy_margin_percent_nft"] = int(cfg.buy_margin_percent_nft or 0)

        for name in _ASSET_PRICING_FIELD_NAMES:
            if name not in keep:
                self.fields.pop(name, None)

    def clean_min_buy_amount(self):
        return self._clean_amount("min_buy_amount")

    def clean_max_buy_amount(self):
        return self._clean_amount("max_buy_amount")

    def _clean_amount(self, field_name: str):
        value = self.cleaned_data.get(field_name)
        if value is None:
            raise ValidationError(_("Enter a valid integer."))
        return Decimal(int(value))

    def clean(self):
        cleaned = super().clean()
        lo = cleaned.get("min_buy_amount")
        hi = cleaned.get("max_buy_amount")
        if lo is not None and hi is not None and hi < lo:
            self.add_error("max_buy_amount", _("Max amount must be ≥ min amount."))

        from .services import (
            PRODUCT_GIFTS,
            PRODUCT_NFT,
            PRODUCT_PREMIUM,
            PRODUCT_STARS,
            asset_product_type,
            build_auto_stars_volume_tiers,
            parse_volume_discount_tiers,
        )

        instance = getattr(self, "instance", None)
        if instance is None or not instance.pk:
            return cleaned
        product = asset_product_type(instance)

        if product == PRODUCT_STARS:
            uzs = cleaned.get("stars_uzs_per_star")
            try:
                uzs = Decimal(uzs if uzs is not None else 0)
            except Exception:  # noqa: BLE001
                uzs = Decimal("0")
            if uzs <= 0:
                self.add_error("stars_uzs_per_star", _("Enter a valid UZS price."))
            else:
                cleaned["stars_uzs_per_star"] = uzs.quantize(Decimal("0.01"))
            max_pct = cleaned.get("stars_volume_max_percent")
            try:
                max_pct = Decimal(str(max_pct if max_pct is not None else "0"))
            except (ArithmeticError, TypeError, ValueError):
                max_pct = Decimal("0")
            if max_pct < 0 or max_pct > 50:
                self.add_error(
                    "stars_volume_max_percent",
                    _("Stars volume max %% must be between 0 and 50."),
                )
            else:
                cleaned["stars_volume_max_percent"] = max_pct.quantize(Decimal("0.01"))
                auto_tiers = build_auto_stars_volume_tiers(cleaned["stars_volume_max_percent"])
                cleaned["stars_volume_discounts"] = [
                    {"min_qty": min_qty, "percent": float(percent)} for min_qty, percent in auto_tiers
                ]

        elif product == PRODUCT_PREMIUM:
            for months in (1, 3, 6, 12):
                field_name = f"premium_uzs_price_{months}"
                raw = cleaned.get(field_name)
                try:
                    uzs = Decimal(raw if raw is not None else 0)
                except Exception:  # noqa: BLE001
                    uzs = Decimal("0")
                if months == 1:
                    cleaned[field_name] = uzs.quantize(Decimal("0.01")) if uzs > 0 else Decimal("0")
                elif uzs <= 0:
                    self.add_error(field_name, _("Enter a valid UZS price."))
                else:
                    cleaned[field_name] = uzs.quantize(Decimal("0.01"))
            raw_premium = cleaned.get("premium_volume_discounts")
            if raw_premium in (None, "", []):
                cleaned["premium_volume_discounts"] = []
            else:
                if isinstance(raw_premium, str):
                    import json

                    try:
                        raw_premium = json.loads(raw_premium.strip() or "[]")
                    except (TypeError, ValueError, json.JSONDecodeError):
                        self.add_error(
                            "premium_volume_discounts",
                            _("Invalid Premium volume discounts."),
                        )
                        raw_premium = None
                if raw_premium is not None:
                    if not isinstance(raw_premium, list):
                        self.add_error(
                            "premium_volume_discounts",
                            _("Invalid Premium volume discounts."),
                        )
                    else:
                        tiers = parse_volume_discount_tiers(raw_premium)
                        cleaned["premium_volume_discounts"] = [
                            {"min_qty": min_qty, "percent": float(percent)}
                            for min_qty, percent in tiers
                        ]

        elif product == PRODUCT_GIFTS:
            margin = cleaned.get("buy_margin_percent_gifts")
            try:
                margin_int = int(margin if margin is not None else 0)
            except (TypeError, ValueError):
                margin_int = -1
            if margin_int < 0 or margin_int > 100:
                self.add_error(
                    "buy_margin_percent_gifts",
                    _("Margin must be between 0 and 100 (3 = 3%)."),
                )
            else:
                cleaned["buy_margin_percent_gifts"] = margin_int

        elif product == PRODUCT_NFT:
            margin = cleaned.get("buy_margin_percent_nft")
            try:
                margin_int = int(margin if margin is not None else 0)
            except (TypeError, ValueError):
                margin_int = -1
            if margin_int < 0 or margin_int > 100:
                self.add_error(
                    "buy_margin_percent_nft",
                    _("Margin must be between 0 and 100 (3 = 3%)."),
                )
            else:
                cleaned["buy_margin_percent_nft"] = margin_int

        return cleaned

    def save(self, commit=True):
        asset = super().save(commit=commit)
        if commit:
            self._save_pricing_to_config(asset)
        return asset

    def _save_pricing_to_config(self, asset: Asset) -> None:
        from .fx import get_usd_uzs_rate
        from .services import (
            PRODUCT_GIFTS,
            PRODUCT_NFT,
            PRODUCT_PREMIUM,
            PRODUCT_STARS,
            asset_product_type,
            get_or_create_app_config,
        )

        product = asset_product_type(asset)
        cfg = get_or_create_app_config()
        rate = get_usd_uzs_rate(cfg.usd_uzs_rate)
        if rate <= 0:
            rate = Decimal("12500")
        update_fields: list[str] = []

        if product == PRODUCT_STARS:
            uzs = Decimal(self.cleaned_data.get("stars_uzs_per_star") or 0).quantize(Decimal("0.01"))
            cfg.buy_price_fixed_stars = True
            cfg.stars_uzs_per_star = uzs
            cfg.stars_usd_per_star = (uzs / rate).quantize(Decimal("0.000001")) if uzs > 0 else Decimal("0")
            cfg.stars_volume_max_percent = Decimal(
                self.cleaned_data.get("stars_volume_max_percent") or 0
            ).quantize(Decimal("0.01"))
            cfg.stars_volume_discounts = self.cleaned_data.get("stars_volume_discounts") or []
            cfg.fragment_send_anonymous = bool(self.cleaned_data.get("fragment_send_anonymous"))
            update_fields = [
                "buy_price_fixed_stars",
                "stars_uzs_per_star",
                "stars_usd_per_star",
                "stars_volume_max_percent",
                "stars_volume_discounts",
                "fragment_send_anonymous",
                "updated_at",
            ]
        elif product == PRODUCT_PREMIUM:
            cfg.buy_price_fixed_premium = True
            for months, uzs_attr, usd_attr in (
                (1, "premium_uzs_price_1", "premium_usd_price_1"),
                (3, "premium_uzs_price_3", "premium_usd_price_3"),
                (6, "premium_uzs_price_6", "premium_usd_price_6"),
                (12, "premium_uzs_price_12", "premium_usd_price_12"),
            ):
                uzs = Decimal(self.cleaned_data.get(f"premium_uzs_price_{months}") or 0).quantize(
                    Decimal("0.01")
                )
                setattr(cfg, uzs_attr, uzs)
                setattr(
                    cfg,
                    usd_attr,
                    (uzs / rate).quantize(Decimal("0.000001")) if uzs > 0 else Decimal("0"),
                )
            cfg.premium_volume_discounts = self.cleaned_data.get("premium_volume_discounts") or []
            cfg.fragment_send_anonymous = bool(self.cleaned_data.get("fragment_send_anonymous"))
            update_fields = [
                "buy_price_fixed_premium",
                "premium_uzs_price_1",
                "premium_usd_price_1",
                "premium_uzs_price_3",
                "premium_usd_price_3",
                "premium_uzs_price_6",
                "premium_usd_price_6",
                "premium_uzs_price_12",
                "premium_usd_price_12",
                "premium_volume_discounts",
                "fragment_send_anonymous",
                "updated_at",
            ]
        elif product == PRODUCT_GIFTS:
            cfg.buy_price_fixed_gifts = False
            cfg.buy_margin_percent_gifts = int(self.cleaned_data.get("buy_margin_percent_gifts") or 0)
            update_fields = [
                "buy_price_fixed_gifts",
                "buy_margin_percent_gifts",
                "updated_at",
            ]
        elif product == PRODUCT_NFT:
            cfg.buy_price_fixed_nft = False
            cfg.buy_margin_percent_nft = int(self.cleaned_data.get("buy_margin_percent_nft") or 0)
            update_fields = [
                "buy_price_fixed_nft",
                "buy_margin_percent_nft",
                "updated_at",
            ]
        else:
            return

        cfg.bump_version()
        if "config_version" not in update_fields:
            update_fields.append("config_version")
        cfg.save(update_fields=update_fields)


@admin.register(Asset, site=admin_site)
class AssetAdmin(UnfoldModelAdmin):
    form = AssetAdminForm
    list_display = (
        "name_display",
        "price_display",
        "margin_display",
        "min_amount_display",
        "max_amount_display",
        "active_display",
    )
    list_display_links = ("name_display",)
    list_filter = ("is_enabled",)
    search_fields = ("name", "symbol")
    readonly_fields = ("name_display",)
    actions = []

    class Media:
        js = ("core/js/admin_uzs_amount.js",)

    def save_model(self, request, obj, form, change):
        # Django admin always uses form.save(commit=False) then this hook — pricing
        # lives on AppConfig, so persist it here (form.save(commit=True) also covers
        # non-admin callers).
        super().save_model(request, obj, form, change)
        if isinstance(form, AssetAdminForm):
            form._save_pricing_to_config(obj)

    def changelist_view(self, request, extra_context=None):
        self._warm_list_pricing_cache()
        return super().changelist_view(request, extra_context)

    def _warm_list_pricing_cache(self) -> None:
        from .fragment_client import (
            STARS_MIN,
            get_premium_price_quote,
            peek_premium_usd_price,
            peek_stars_usd_price,
        )
        from .services import get_or_create_app_config, get_usd_uzs_rate

        cfg = get_or_create_app_config()
        self._list_cfg = cfg
        try:
            self._list_usd_uzs = get_usd_uzs_rate(cfg.usd_uzs_rate)
        except Exception:  # noqa: BLE001
            fb = Decimal(str(getattr(cfg, "usd_uzs_rate", 0) or 0))
            self._list_usd_uzs = fb if fb > 0 else Decimal("12500")
        sample = peek_stars_usd_price(STARS_MIN)
        if sample is not None and sample > 0 and STARS_MIN > 0:
            self._list_star_cost_usd = (sample / Decimal(STARS_MIN)).quantize(Decimal("0.000001"))
        else:
            self._list_star_cost_usd = None
        premium_costs: dict[int, Decimal | None] = {}
        for months in (3, 6, 12):
            cost = peek_premium_usd_price(months)
            if cost is None or cost <= 0:
                try:
                    cost = get_premium_price_quote(months)["usd"]
                except Exception:  # noqa: BLE001
                    cost = None
            premium_costs[months] = cost
        self._list_premium_cost_usd = premium_costs

    def _list_config(self):
        cfg = getattr(self, "_list_cfg", None)
        if cfg is not None:
            return cfg
        from .services import get_or_create_app_config

        cfg = get_or_create_app_config()
        self._list_cfg = cfg
        return cfg

    @staticmethod
    def _format_margin_pct(value: Decimal | None) -> str:
        if value is None:
            return "—"
        quantized = value.quantize(Decimal("0.01"))
        if quantized == quantized.to_integral_value():
            return f"{int(quantized)}%"
        text = format(quantized, "f").rstrip("0").rstrip(".")
        return f"{text}%"

    @staticmethod
    def _implied_margin_pct(*, retail_usd: Decimal, cost_usd: Decimal | None) -> Decimal | None:
        if cost_usd is None or cost_usd <= 0 or retail_usd <= 0:
            return None
        return ((retail_usd - cost_usd) / cost_usd * Decimal("100")).quantize(Decimal("0.01"))

    def _stars_retail_usd(self, cfg) -> Decimal:
        usd = Decimal(getattr(cfg, "stars_usd_per_star", 0) or 0)
        if usd > 0:
            return usd
        uzs = Decimal(getattr(cfg, "stars_uzs_per_star", 0) or 0)
        rate = Decimal(getattr(self, "_list_usd_uzs", 0) or 0)
        if uzs > 0 and rate > 0:
            return (uzs / rate).quantize(Decimal("0.000001"))
        return Decimal("0")

    def _premium_retail_usd(self, cfg, months: int) -> Decimal:
        field_usd = {
            1: "premium_usd_price_1",
            3: "premium_usd_price_3",
            6: "premium_usd_price_6",
            12: "premium_usd_price_12",
        }[months]
        usd = Decimal(getattr(cfg, field_usd, 0) or 0)
        if usd > 0:
            return usd
        field_uzs = {
            1: "premium_uzs_price_1",
            3: "premium_uzs_price_3",
            6: "premium_uzs_price_6",
            12: "premium_uzs_price_12",
        }[months]
        uzs = Decimal(getattr(cfg, field_uzs, 0) or 0)
        rate = Decimal(getattr(self, "_list_usd_uzs", 0) or 0)
        if uzs > 0 and rate > 0:
            return (uzs / rate).quantize(Decimal("0.000001"))
        return Decimal("0")

    def get_queryset(self, request):
        from .services import DEFAULT_NFT_ASSET, PRODUCT_NFT

        qs = super().get_queryset(request)
        return qs.exclude(symbol__iexact=DEFAULT_NFT_ASSET).exclude(
            metadata__product_type__iexact=PRODUCT_NFT
        )

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        if obj is None:
            return super().has_change_permission(request, obj)
        from .services import PRODUCT_NFT, asset_product_type

        if asset_product_type(obj) == PRODUCT_NFT:
            return False
        return super().has_change_permission(request, obj)

    def get_fields(self, request, obj=None):
        base = ["name_display", "is_enabled", "min_buy_amount", "max_buy_amount"]
        if obj is None:
            return base
        from .services import (
            PRODUCT_GIFTS,
            PRODUCT_PREMIUM,
            PRODUCT_STARS,
            asset_product_type,
        )

        product = asset_product_type(obj)
        if product == PRODUCT_STARS:
            return [
                *base,
                "stars_uzs_per_star",
                "stars_volume_max_percent",
                "fragment_send_anonymous",
            ]
        if product == PRODUCT_PREMIUM:
            return [
                *base,
                "premium_uzs_price_1",
                "premium_uzs_price_3",
                "premium_uzs_price_6",
                "premium_uzs_price_12",
                "premium_volume_discounts",
                "fragment_send_anonymous",
            ]
        if product == PRODUCT_GIFTS:
            return [*base, "buy_margin_percent_gifts"]
        return base

    def get_fieldsets(self, request, obj=None):
        return [(None, {"fields": self.get_fields(request, obj)})]

    @staticmethod
    def _amount_spaced(value) -> str:
        if value is None or value == "":
            return "—"
        try:
            return format_uzs_spaced(int(value))
        except (TypeError, ValueError, OverflowError):
            return format_uzs_spaced(value)

    @admin.display(description=_("Asset"), ordering="name")
    def name_display(self, obj: Asset | None = None):
        return asset_display_name(obj)

    @admin.display(description=_("Price"))
    def price_display(self, obj: Asset | None = None):
        if obj is None:
            return "—"
        from .services import PRODUCT_GIFTS, PRODUCT_PREMIUM, PRODUCT_STARS, asset_product_type

        product = asset_product_type(obj)
        cfg = self._list_config()
        if product == PRODUCT_STARS:
            uzs = Decimal(getattr(cfg, "stars_uzs_per_star", 0) or 0)
            if uzs <= 0:
                return "—"
            return f"{format_uzs_spaced(uzs)} {_('sum')}"
        if product == PRODUCT_PREMIUM:
            parts: list[str] = []
            for field in (
                "premium_uzs_price_1",
                "premium_uzs_price_3",
                "premium_uzs_price_6",
                "premium_uzs_price_12",
            ):
                uzs = Decimal(getattr(cfg, field, 0) or 0)
                parts.append(format_uzs_spaced(uzs) if uzs > 0 else "—")
            if all(part == "—" for part in parts):
                return "—"
            return f"{' · '.join(parts)} {_('sum')}"
        if product == PRODUCT_GIFTS:
            return "—"
        return "—"

    @admin.display(description=_("Margin"))
    def margin_display(self, obj: Asset | None = None):
        if obj is None:
            return "—"
        from .services import (
            PRODUCT_GIFTS,
            PRODUCT_PREMIUM,
            PRODUCT_STARS,
            asset_product_type,
            normalize_buy_margin_percent,
        )

        product = asset_product_type(obj)
        cfg = self._list_config()
        if product == PRODUCT_GIFTS:
            return self._format_margin_pct(
                Decimal(normalize_buy_margin_percent(getattr(cfg, "buy_margin_percent_gifts", None)))
            )
        if product == PRODUCT_STARS:
            retail = self._stars_retail_usd(cfg)
            cost = getattr(self, "_list_star_cost_usd", None)
            return self._format_margin_pct(
                self._implied_margin_pct(retail_usd=retail, cost_usd=cost)
            )
        if product == PRODUCT_PREMIUM:
            costs = getattr(self, "_list_premium_cost_usd", {}) or {}
            parts: list[str] = []
            for months in (3, 6, 12):
                implied = self._implied_margin_pct(
                    retail_usd=self._premium_retail_usd(cfg, months),
                    cost_usd=costs.get(months),
                )
                parts.append(self._format_margin_pct(implied))
            if all(part == "—" for part in parts):
                return "—"
            return " · ".join(parts)
        return "—"

    @admin.display(description=_("Active_f"), boolean=True, ordering="is_enabled")
    def active_display(self, obj: Asset | None = None):
        return bool(obj.is_enabled) if obj is not None else False

    @admin.display(description=_("Min amount"), ordering="min_buy_amount")
    def min_amount_display(self, obj: Asset | None = None):
        if obj is None:
            return "—"
        return self._amount_spaced(obj.min_buy_amount)

    @admin.display(description=_("Max amount"), ordering="max_buy_amount")
    def max_amount_display(self, obj: Asset | None = None):
        if obj is None:
            return "—"
        return self._amount_spaced(obj.max_buy_amount)


@admin.register(StarsPackage, site=admin_site)
class StarsPackageAdmin(UnfoldModelAdmin):
    list_display = ("quantity", "sort_order", "is_enabled", "is_default", "updated_at")
    list_editable = ("sort_order", "is_enabled", "is_default")
    list_filter = ("is_enabled", "is_default")
    ordering = ("sort_order", "quantity")


@admin.register(BuyOrder, site=admin_site)
class BuyOrderAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "order_number_display",
        "client_display",
        "type_display",
        "amount_display",
        "recipient_display",
        "colored_status",
        "created_at_display",
    )
    list_display_links = ("order_number_display",)
    list_select_related = ("user", "asset", "assigned_partner")
    list_filter = (
        "status",
        "assigned_partner",
        "freeze_code",
        "freeze_source",
        "manual_fulfill_only",
        "asset",
        "fiat_currency",
        "dry_run",
    )

    # The provider is the only editable field; everything else stays browse-only.
    def has_change_permission(self, request, obj=None):
        if request.method == "POST" and obj is not None:
            return True
        return super().has_change_permission(request, obj)

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        return [name for name in fields if name != "assigned_partner"]

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "assigned_partner":
            kwargs["empty_label"] = "StarPay"
            kwargs["queryset"] = self._suitable_partners(request)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def _suitable_partners(self, request):
        """Partners that can take this order. StarPay stays the empty choice."""
        from .models import Partner

        active = Partner.objects.filter(
            is_blocked=False,
            is_frozen=False,
            deleted_at__isnull=True,
            max_order_amount_uzs__isnull=False,
        )
        match = getattr(request, "resolver_match", None)
        object_id = match.kwargs.get("object_id") if match else None
        order = BuyOrder.objects.filter(pk=object_id).select_related("asset").first() if object_id else None
        if order is None:
            return active
        from .order_notify import catalog_product_type

        product = catalog_product_type(order)
        suitable = Partner.objects.none()
        currency = (order.fiat_currency or "").upper()
        if product in {"stars", "premium"} and currency == "UZS" and order.amount_fiat is not None:
            suitable = active.filter(max_order_amount_uzs__gte=order.amount_fiat)
        if order.assigned_partner_id:
            suitable = (suitable | Partner.objects.filter(pk=order.assigned_partner_id)).distinct()
        return suitable

    def save_model(self, request, obj, form, change):
        # Never write the whole row: fulfilment workers update it concurrently.
        if "assigned_partner" not in form.changed_data:
            return
        from django.db import transaction

        with transaction.atomic():
            order = BuyOrder.objects.select_for_update().get(pk=obj.pk)
            # Once a payout is claimed the paying wallet is fixed.
            claimed = OnChainTransfer.objects.filter(idempotency_key=f"payout:{order.id}").exclude(
                status=OnChainTransfer.STATUS_FAILED
            )
            if order.status == BuyOrder.STATUS_COMPLETED or claimed.exists():
                messages.error(request, _("The provider cannot be changed after payout has started."))
                return
            if obj.assigned_partner and not obj.assigned_partner.accepts_orders:
                messages.error(request, _("This partner cannot receive orders."))
                return
            if obj.assigned_partner:
                from .partner_routing import OPEN_STATUSES

                if order.status in OPEN_STATUSES:
                    busy = obj.assigned_partner.orders.filter(status__in=OPEN_STATUSES).exclude(pk=order.pk).count()
                    if busy >= obj.assigned_partner.max_open_orders:
                        messages.error(
                            request, _("This partner already has the maximum number of orders in progress.")
                        )
                        return
            order.assigned_partner = obj.assigned_partner
            meta = dict(order.metadata or {})
            meta.pop("partner_commission_percent", None)
            if order.assigned_partner:
                from .order_notify import catalog_product_type

                rate = order.assigned_partner.commission_for(catalog_product_type(order))
                meta["partner_commission_percent"] = str(rate)
            order.metadata = meta
            order.save(update_fields=["assigned_partner", "metadata", "updated_at"])

    search_fields = (
        "number",
        "id",
        "recipient",
        "destination_address",
        "user__telegram_id",
        "user__username",
        "payout_tx_hash",
    )
    actions_detail = [
        "order_process",
        "order_check_payout",
        "order_mark_complete",
        "order_mark_cancelled",
        "order_freeze",
        "order_unfreeze",
        "toggle_manual_fulfill",
    ]
    readonly_fields = (
        "order_number_display",
        "user",
        "asset",
        "amount_crypto_display",
        "recipient_display",
        "cost_display",
        "margin_display",
        "discount_total_display",
        "subscription_plan_display",
        "purchase_discount_display",
        "cost_before_discount_display",
        "stonfi_raw",
        "paid_at",
        "completed_at",
        "failed_at",
        "failure_reason",
        "failure_code",
        "frozen_at",
        "freeze_reason",
        "freeze_code",
        "freeze_source_display",
        "manual_fulfill_display",
        "metadata",
        "created_at",
        "colored_status",
    )
    exclude = (
        "status",
                    "destination_address",
        "recipient",
                    "fiat_currency",
                    "amount_fiat",
        "amount_crypto",
                    "amount_usdt_cost",
                    "amount_usdt_charged",
                    "margin_percent",
                    "subscription_discount_percent",
                    "subscription_plan",
                    "amount_fiat_before_discount",
        "quote_expires_at",
        "swap_tx_hash",
        "payout_tx_hash",
        "idempotency_key",
        "freeze_source",
                    "dry_run",
                    "manual_fulfill_only",
        "number",
        "id",
        "updated_at",
    )
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "order_number_display",
                    "user",
                    "asset",
                    "colored_status",
                    "amount_crypto_display",
                    "recipient_display",
                    "cost_display",
                    "margin_display",
                    "manual_fulfill_display",
                    "assigned_partner",
                )
            },
        ),
        (
            _("Discount"),
            {
                "fields": (
                    "discount_total_display",
                    "subscription_plan_display",
                    "purchase_discount_display",
                    "cost_before_discount_display",
                ),
            },
        ),
        (
            _("Fragment"),
            {"fields": ("stonfi_raw",), "classes": ("collapse",)},
        ),
        (
            _("Details"),
            {
                "fields": (
                    "paid_at",
                    "completed_at",
                    "failed_at",
                    "failure_code",
                    "failure_reason",
                    "frozen_at",
                    "freeze_code",
                    "freeze_reason",
                    "freeze_source_display",
                    "metadata",
                    "created_at",
                ),
                "classes": ("collapse",),
            },
        ),
    )

    @staticmethod
    def _order_detail_has_value(value) -> bool:
        if value is None:
            return False
        if isinstance(value, str):
            return bool(value.strip())
        return True

    def get_fieldsets(self, request, obj=None):
        del request
        fieldsets = list(self.fieldsets)
        if obj is None:
            return fieldsets
        optional = {
            "completed_at": obj.completed_at,
            "failed_at": obj.failed_at,
            "failure_code": obj.failure_code,
            "failure_reason": obj.failure_reason,
            "frozen_at": obj.frozen_at,
            "freeze_code": obj.freeze_code,
            "freeze_reason": obj.freeze_reason,
            "freeze_source_display": obj.freeze_source,
        }
        hide = {name for name, value in optional.items() if not self._order_detail_has_value(value)}
        if not hide:
            return fieldsets
        out = []
        for title, opts in fieldsets:
            fields = tuple(f for f in opts.get("fields", ()) if f not in hide)
            out.append((title, {**opts, "fields": fields}))
        return out

    @admin.display(description=_("Order"), ordering="number")
    def order_number_display(self, obj: BuyOrder | None = None):
        if obj is None:
            return "—"
        return obj.number

    @admin.display(description=_("Client"), ordering="user")
    def client_display(self, obj: BuyOrder | None = None):
        if obj is None or obj.user_id is None:
            return "—"
        user = obj.user
        full = f"{(user.telegram_first_name or '').strip()} {(user.telegram_last_name or '').strip()}".strip()
        label = full or str(user).strip() or f"#{user.pk}"
        url = reverse("admin:core_user_change", args=[user.pk])
        return format_html(
            '<div class="flex items-center gap-4">{}'
            '<a href="{}" class="text-font-default-light hover:underline dark:text-font-default-dark">{}</a>'
            "</div>",
            admin_user_avatar_html(user, size=32),
            url,
            label,
        )

    @admin.display(description=_("Type"), ordering="asset__symbol")
    def type_display(self, obj: BuyOrder):
        from .order_notify import catalog_product_type

        labels = {
            "stars": _("Stars"),
            "premium": _("Premium"),
            "gifts": _("Gifts"),
            "nft": _("NFT"),
        }
        product = catalog_product_type(obj)
        if product in labels:
            return status_badge(
                product,
                label=str(labels[product]),
                colors=ORDER_PRODUCT_TYPE_COLORS,
            )
        symbol = str(getattr(obj.asset, "symbol", "") or "").strip()
        if not symbol:
            return "—"
        return status_badge("inactive", label=symbol)

    @admin.display(description=_("Amount"), ordering="amount_crypto")
    def amount_crypto_display(self, obj: BuyOrder | None = None):
        if obj is None:
            return "—"
        from .admin_stars import stars_amount_html

        return stars_amount_html(obj.amount_crypto)

    def _fiat_cost_label(self, obj: BuyOrder) -> str:
        from .order_notify import _format_uzs_amount

        amount = _format_uzs_amount(obj.amount_fiat)
        code = (obj.fiat_currency or "UZS").upper()
        currency = _("sum") if code == "UZS" else code
        return f"{amount} {currency}"

    @admin.display(description=_("Amount"), ordering="amount_fiat")
    def amount_display(self, obj: BuyOrder | None = None):
        if obj is None:
            return "—"
        return self._fiat_cost_label(obj)

    @admin.display(description=_("Cost"), ordering="amount_fiat")
    def cost_display(self, obj: BuyOrder | None = None):
        if obj is None:
            return "—"
        return self._fiat_cost_label(obj)

    @admin.display(description=_("Margin"), ordering="margin_percent")
    def margin_display(self, obj: BuyOrder | None = None):
        if obj is None:
            return "—"
        return f"{obj.margin_percent}%"

    @staticmethod
    def _volume_discount_percent(obj: BuyOrder):
        from decimal import Decimal, InvalidOperation

        raw = obj.stonfi_raw if isinstance(obj.stonfi_raw, dict) else {}
        pricing = raw.get("pricing") if isinstance(raw, dict) else None
        if isinstance(pricing, dict) and pricing.get("volume_discount_percent") is not None:
            try:
                return Decimal(str(pricing["volume_discount_percent"]))
            except (InvalidOperation, ValueError, TypeError):
                pass
        from .order_notify import catalog_product_type
        from .services import get_or_create_app_config, volume_discount_percent

        product = catalog_product_type(obj)
        qty = int(obj.amount_crypto or 0)
        try:
            return Decimal(
                str(volume_discount_percent(get_or_create_app_config(), product, qty) or 0)
            )
        except Exception:  # noqa: BLE001
            return Decimal("0")

    @admin.display(description=_("Total discount"))
    def discount_total_display(self, obj: BuyOrder | None = None):
        if obj is None:
            return "—"
        from decimal import Decimal, InvalidOperation

        before = obj.amount_fiat_before_discount
        after = obj.amount_fiat
        if before is not None and after is not None:
            try:
                before_d = Decimal(str(before))
                after_d = Decimal(str(after))
            except (InvalidOperation, ValueError, TypeError):
                before_d = Decimal("0")
                after_d = Decimal("0")
            if before_d > 0 and after_d <= before_d:
                total = (Decimal("1") - (after_d / before_d)) * Decimal("100")
                return _format_discount_percent(total)
        try:
            sub = Decimal(str(obj.subscription_discount_percent or 0))
        except (InvalidOperation, ValueError, TypeError):
            sub = Decimal("0")
        vol = self._volume_discount_percent(obj)
        factor = (Decimal("1") - vol / Decimal("100")) * (Decimal("1") - sub / Decimal("100"))
        total = (Decimal("1") - factor) * Decimal("100")
        return _format_discount_percent(total)

    @admin.display(description=_("Subscription"), ordering="subscription_plan")
    def subscription_plan_display(self, obj: BuyOrder | None = None):
        if obj is None:
            return "—"
        return _format_discount_percent(obj.subscription_discount_percent)

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        label = str(_("Subscription"))
        if object_id:
            obj = self.get_object(request, object_id)
            plan = getattr(obj, "subscription_plan", None) if obj is not None else None
            plan_title = (getattr(plan, "title", None) or "").strip() if plan is not None else ""
            if plan_title:
                label = f"{label} ({plan_title})"
        previous = getattr(type(self).subscription_plan_display, "short_description", None)
        type(self).subscription_plan_display.short_description = label
        try:
            return super().changeform_view(request, object_id, form_url, extra_context)
        finally:
            if previous is None:
                type(self).subscription_plan_display.short_description = str(_("Subscription"))
            else:
                type(self).subscription_plan_display.short_description = previous

    @admin.display(description=_("Purchase"))
    def purchase_discount_display(self, obj: BuyOrder | None = None):
        if obj is None:
            return "—"
        return _format_discount_percent(self._volume_discount_percent(obj))

    @admin.display(description=_("Original cost"), ordering="amount_fiat_before_discount")
    def cost_before_discount_display(self, obj: BuyOrder | None = None):
        if obj is None:
            return "—"
        before = obj.amount_fiat_before_discount
        if before is None:
            return self._fiat_cost_label(obj)
        from .order_notify import _format_uzs_amount

        amount = _format_uzs_amount(before)
        code = (obj.fiat_currency or "UZS").upper()
        currency = _("sum") if code == "UZS" else code
        return f"{amount} {currency}"

    @admin.display(description=_("Manual"), boolean=True, ordering="manual_fulfill_only")
    def manual_fulfill_display(self, obj: BuyOrder | None = None):
        if obj is None:
            return False
        return bool(obj.manual_fulfill_only)

    @admin.display(description=_("Freeze source"), ordering="freeze_source")
    def freeze_source_display(self, obj: BuyOrder | None = None):
        if obj is None:
            return "—"
        value = (obj.freeze_source or "").strip()
        return value or "—"

    @admin.display(description=_("Recipient"), ordering="recipient")
    def recipient_display(self, obj: BuyOrder | None = None):
        if obj is None:
            return "—"
        raw = (obj.recipient or obj.destination_address or "").strip().lstrip("@")
        if not raw:
            return "—"
        url = f"https://t.me/{raw}"
        return format_html(
            '<a href="{}" target="_blank" rel="noopener noreferrer" '
            'class="text-primary-600 hover:underline dark:text-primary-500">{}</a>',
            url,
            raw,
    )

    @admin.display(description=_("Status"))
    def colored_status(self, obj):
        if obj.status == BuyOrder.STATUS_FROZEN:
            code = (obj.freeze_code or "").strip().upper()
            source = (obj.freeze_source or "").strip().lower()
            if source == "risk_engine" or code in {
                "RISK_HOLD",
                "NEW_ACCOUNT",
                "AMOUNT_HOLD",
                "USER_BLOCKED",
                "ACCOUNT_FROZEN",
            }:
                label = _("Frozen (Risk)")
            elif code in {"TREASURY_NOT_FUNDED", "INSUFFICIENT_TREASURY", "LIVE_EXECUTION_REQUIRED"}:
                label = _("Frozen (Funds)")
            elif code:
                label = _("Frozen (%(code)s)") % {"code": code}
            else:
                label = _("Frozen")
            return status_badge(obj.status, label=label)
        return status_badge(obj.status, label=obj.get_status_display())

    @admin.display(description=_("Date"), ordering="created_at")
    def created_at_display(self, obj: BuyOrder):
        return obj.created_at

    def get_actions_detail(self, request, object_id):
        obj = self.get_object(request, object_id)
        if not obj:
            return []

        # Explicit matrix — never fall through to "show almost everything".
        by_status: dict[str, set[str]] = {
            BuyOrder.STATUS_PENDING_PAYMENT: {
                "order_process",
                "order_mark_complete",
                "order_mark_cancelled",
                "toggle_manual_fulfill",
            },
            BuyOrder.STATUS_PAID: {
                "order_process",
                "order_mark_complete",
                "order_freeze",
                "toggle_manual_fulfill",
            },
            BuyOrder.STATUS_FULFILLING: {
                "order_process",
                "order_mark_complete",
                "order_freeze",
                "toggle_manual_fulfill",
            },
            BuyOrder.STATUS_SWAPPING: {
                "order_process",
                "order_mark_complete",
                "order_freeze",
                "toggle_manual_fulfill",
            },
            BuyOrder.STATUS_SENDING: {
                "order_process",
                "order_mark_complete",
                "order_freeze",
                "toggle_manual_fulfill",
            },
            BuyOrder.STATUS_FAILED: {
                "order_process",
                "order_mark_complete",
                "order_mark_cancelled",
                "order_freeze",
                "toggle_manual_fulfill",
            },
            BuyOrder.STATUS_FROZEN: {
                "order_unfreeze",
                "order_mark_complete",
                "order_mark_cancelled",
                "toggle_manual_fulfill",
            },
            # Terminal / pre-pay: no detail actions.
            BuyOrder.STATUS_COMPLETED: set(),
            BuyOrder.STATUS_CANCELLED: set(),
            BuyOrder.STATUS_EXPIRED: set(),
            BuyOrder.STATUS_QUOTE: set(),
        }
        keep = by_status.get(obj.status)
        if keep is None:
            return []
        if not keep:
            return []
        if obj.status != BuyOrder.STATUS_PENDING_PAYMENT:
            keep = set(keep) | {"order_check_payout"}
        # Manual fulfill only: no system Process (would double-send with hand delivery).
        from .services import is_manual_premium_order

        if getattr(obj, "manual_fulfill_only", False) or is_manual_premium_order(obj):
            keep = set(keep) - {"order_process"}

        actions = list(super().get_actions_detail(request, object_id))
        return [a for a in actions if _unfold_action_name(a) in keep]

    def _order_change_redirect(self, object_id):
        return HttpResponseRedirect(reverse("admin:core_buyorder_change", args=[object_id]))

    @action(description=_("Toggle manual fulfill only"))
    def toggle_manual_fulfill(self, request, object_id):
        order = BuyOrder.objects.filter(pk=object_id).first()
        if not order:
            messages.error(request, _("Order not found"))
            return self._order_change_redirect(object_id)
        from .services import abort_fragment_fulfill_retries

        order.manual_fulfill_only = not bool(order.manual_fulfill_only)
        update_fields = ["manual_fulfill_only", "updated_at"]
        if order.manual_fulfill_only:
            # Drop any pending system-fulfill intent so queued workers no-op cleanly.
            meta = dict(order.metadata or {})
            meta.pop("admin_fulfill_requested", None)
            meta.pop("admin_fulfill_requested_at", None)
            meta["manual_fulfill_only_at"] = timezone.now().isoformat()
            order.metadata = meta
            update_fields.append("metadata")
        order.save(update_fields=update_fields)
        if order.manual_fulfill_only:
            abort_fragment_fulfill_retries(order, reason="manual_fulfill_only")
        if order.manual_fulfill_only:
            messages.success(
                request,
                _(
                    "Manual fulfill ON — all system fulfill blocked "
                    "(auto, Process, retries). Send Stars yourself, then Mark as complete only."
                ),
            )
        else:
            messages.success(
                request,
                _("Manual fulfill OFF — system fulfill and Process allowed again."),
            )
        return self._order_change_redirect(object_id)

    @action(description=_("Process"))
    def order_process(self, request, object_id):
        """Mark paid (skip card scrape) and enqueue fulfill immediately. Not allowed while frozen."""
        try:
            order = BuyOrder.objects.filter(pk=object_id).only("status").first()
            if order and order.status == BuyOrder.STATUS_FROZEN:
                messages.error(
                    request,
                    _("Order is frozen — Unfreeze first, then Process."),
                )
                return self._order_change_redirect(object_id)
            result = admin_process_order(order_id=str(object_id))
            if result.get("already_done"):
                messages.info(request, _("Order already completed."))
            elif result.get("chain_check"):
                messages.success(
                    request,
                    _("Payment was already on chain — order completed: %(reason)s")
                    % {"reason": result["chain_check"].get("reason") or ""},
                )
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

    @action(description=_("Check payout on chain"))
    def order_check_payout(self, request, object_id):
        """Match the Fragment payment journal against the wallet history.

        Found → completes the order; provably not sent → releases the claim (and re-queues
        active orders). Anything else only records the verdict and candidate transactions.
        """
        from .payout_verify import VERDICT_NOT_SENT, VERDICT_SENT, resolve_ambiguous_payout

        try:
            result = resolve_ambiguous_payout(str(object_id), apply=True, source="admin")
        except Exception as exc:  # noqa: BLE001
            logger.exception("order_check_payout failed order=%s", object_id)
            messages.error(request, _("Chain check failed: %(error)s") % {"error": exc})
            return self._order_change_redirect(object_id)

        verdict = result.get("verdict") or "unknown"
        text = f"{verdict}: {result.get('reason') or ''}"
        if result.get("tx_hashes"):
            text += " · " + ", ".join(
                f"https://tonviewer.com/transaction/{h}" for h in result["tx_hashes"][:3]
            )
        for cand in (result.get("candidates") or [])[:5]:
            text += f" · candidate {cand.get('amount_nano', 0) / 1e9:.4f} TON {cand.get('url')}"
        if verdict == VERDICT_SENT:
            messages.success(request, text)
        elif verdict == VERDICT_NOT_SENT and result.get("applied"):
            messages.success(
                request,
                text
                + (
                    " · re-queued"
                    if result.get("requeued")
                    else " · claim released — Unfreeze/Process to retry"
                ),
            )
        else:
            messages.warning(request, text)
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

    @action(description=_("Mark as cancelled"))
    def order_mark_cancelled(self, request, object_id):
        """Cancel pending payment (free pay slot) or mark failed orders cancelled."""
        try:
            admin_cancel_order(order_id=str(object_id))
            messages.success(request, _("Order cancelled."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_cancel_order failed order=%s", object_id)
            messages.error(
                request,
                _("Mark as cancelled failed: %(error)s") % {"error": exc},
            )
        return self._order_change_redirect(object_id)

    @action(description=_("Freeze"))
    def order_freeze(self, request, object_id):
        from .risk.freeze import admin_freeze_order

        try:
            admin_freeze_order(order_id=str(object_id), reason="Manually frozen by admin")
            messages.success(request, _("Order frozen. User still sees Processing."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_freeze_order failed order=%s", object_id)
            messages.error(request, _("Freeze failed: %(error)s") % {"error": exc})
        return self._order_change_redirect(object_id)

    @action(description=_("Unfreeze"))
    def order_unfreeze(self, request, object_id):
        """Clear freeze only — does not enqueue fulfillment."""
        from .risk.freeze import admin_unfreeze_order

        try:
            result = admin_unfreeze_order(order_id=str(object_id))
            messages.success(
                request,
                _(
                    "Order unfrozen (status → %(status)s). "
                    "Use Process when ready to fulfill."
                )
                % {"status": result.get("status") or "—"},
            )
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_unfreeze_order failed order=%s", object_id)
            messages.error(request, _("Unfreeze failed: %(error)s") % {"error": exc})
        return self._order_change_redirect(object_id)


class PaymentCardForm(forms.ModelForm):
    number = forms.CharField(
        label=_("Card number"),
        required=False,
        help_text="",
        widget=UnfoldAdminTextInputWidget(
            attrs={
                "autocomplete": "off",
                "inputmode": "numeric",
                "spellcheck": "false",
                "maxlength": "23",
                "placeholder": "1111 1111 1111 1111",
            }
        ),
    )

    brand = forms.ChoiceField(
        label=_("Payment monitoring"),
        choices=PaymentCard.BRAND_CHOICES,
        widget=forms.RadioSelect,
        initial=PaymentCard.BRAND_HUMO,
    )

    class Meta:
        model = PaymentCard
        fields = ("first_name", "last_name", "brand")

    @staticmethod
    def _format_card_number(value: str) -> str:
        digits = "".join(ch for ch in (value or "") if ch.isdigit())[:19]
        return " ".join(digits[i : i + 4] for i in range(0, len(digits), 4))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Never prefill PAN into the input value — show mask only as placeholder.
        self.fields["number"].initial = ""
        self.fields["number"].help_text = ""
        inst = self.instance
        if inst and inst.pk and inst.number:
            self.fields["number"].widget.attrs["placeholder"] = mask_card_number(inst.number)
        if inst and inst.pk:
            self.fields["brand"].initial = inst.brand or PaymentCard.BRAND_HUMO

    def clean(self):
        cleaned = super().clean()
        typed = self._format_card_number(cleaned.get("number") or "")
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
    list_display = ("id", "holder_name_display", "number_masked", "brand", "updated_at")
    fields = ("number", "first_name", "last_name", "brand")

    class Media:
        js = ("core/js/admin_payment_card.js",)

    @admin.display(description=_("Cardholder"))
    def holder_name_display(self, obj=None):
        return (obj.holder_name if obj else "") or "—"

    @admin.display(description=_("Card number"))
    def number_masked(self, obj=None):
        return mask_card_number(obj.number) if obj else ""


from . import admin_accounts  # noqa: F401  — registers AccountAdmin hub
from . import admin_partners  # noqa: F401  — read-only partner settings


class TelegramGiftAdminForm(forms.ModelForm):
    class Meta:
        model = TelegramGift
        fields = ("title_en", "title_ru", "title_uz", "is_available")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = {
            "title_en": _("Name (English)"),
            "title_ru": _("Name (Russian)"),
            "title_uz": _("Name (Uzbek)"),
            "is_available": _("Active_f"),
        }
        for name, label in labels.items():
            field = self.fields.get(name)
            if field is None:
                continue
            field.label = label
            field.help_text = ""

    def clean_is_available(self):
        value = bool(self.cleaned_data.get("is_available"))
        if value and self.instance.pk and not self.instance.telegram_present:
            raise ValidationError(_("This gift no longer exists in Telegram."))
        return value


@admin.register(TelegramGift, site=admin_site)
class TelegramGiftAdmin(UnfoldModelAdmin):
    form = TelegramGiftAdminForm
    list_display = (
        "cover_display",
        "name_display",
        "cost_display",
        "status_display",
    )
    list_select_related = ("media_revision",)
    list_filter = ("is_available",)
    search_fields = ("gift_id", "title_en", "title_ru", "title_uz")
    readonly_fields = (
        "gift_id",
        "star_count",
        "is_animated",
        "telegram_present",
        "media_revision",
        "synced_at",
        "created_at",
        "updated_at",
        "cost_display",
        "preview_html",
        "status_display",
    )
    # Sync helpers kept below for revive; hide admin action buttons.
    actions = []
    actions_list = []
    fieldsets = (
        (
            None,
            {"fields": ("title_en", "title_ru", "title_uz", "is_available", "status_display")},
        ),
        (
            _("Gift_"),
            {"fields": ("cost_display", "preview_html")},
        ),
    )

    def _gift_cover_url(self, obj: TelegramGift) -> str:
        from .gift_media_proxy import gift_proxy_preview_path

        url = gift_proxy_preview_path(obj.gift_id)
        if obj.media_revision_id:
            rev = obj.media_revision
            if rev and rev.preview_id and rev.preview.url:
                return rev.preview.url
            if rev and rev.thumb_id and rev.thumb.url:
                return rev.thumb.url
        return url

    @admin.display(description=_("Cover"))
    def cover_display(self, obj: TelegramGift | None = None):
        if not obj:
            return "—"
        return format_html(
            '<img src="{}" alt="" '
            'style="width:40px;height:40px;object-fit:contain;border-radius:8px;" '
            'loading="lazy" />',
            self._gift_cover_url(obj),
        )

    @admin.display(description=_("Name"), ordering="title_en")
    def name_display(self, obj: TelegramGift | None = None):
        if not obj:
            return "—"
        return (obj.title_en or "").strip() or "—"

    @admin.display(description=_("Cost"), ordering="star_count")
    def cost_display(self, obj: TelegramGift | None = None):
        if not obj:
            return "—"
        from .admin_stars import stars_amount_html

        return stars_amount_html(obj.star_count)

    @admin.display(description=_("Status"), ordering="is_available")
    def status_display(self, obj: TelegramGift | None = None):
        if not obj:
            return "—"
        if obj.is_available:
            return status_badge("active", label=str(_("Active_f")))
        return status_badge("inactive", label=str(_("Inactive_f")))

    @admin.display(description=_("Cover"))
    def preview_html(self, obj=None):
        if not obj:
            return "—"
        return format_html(
            '<img src="{}" alt="" style="max-height:96px;border-radius:8px;" loading="lazy" />',
            self._gift_cover_url(obj),
        )

    def _run_gift_sync(self, request):
        from .gift_sync import sync_telegram_gifts

        try:
            result = sync_telegram_gifts(force=True)
        except Exception as exc:  # noqa: BLE001
            messages.error(request, _("Sync failed: %(error)s") % {"error": exc})
            return
        if not result.get("ok"):
            messages.warning(request, _("Sync skipped: %(reason)s") % {"reason": result})
            return
        messages.success(request, _("Gifts synced: %(result)s") % {"result": result})

    @admin.action(description=_("Sync gifts from Telegram"))
    def sync_gifts_now(self, request, queryset):
        del queryset
        self._run_gift_sync(request)

    @action(description=_("Sync gifts from Telegram"))
    def sync_gifts_list(self, request):
        self._run_gift_sync(request)
        return HttpResponseRedirect(reverse("admin:core_telegramgift_changelist"))


class SpacedUzsDecimalField(forms.DecimalField):
    """Decimal field that shows ``100 000`` / ``100 000.01`` (no trailing ``.00``)."""

    def prepare_value(self, value):
        if value in (None, ""):
            return value
        if isinstance(value, str) and any(ch in value for ch in (" ", "\u00a0", ".", ",")):
            # Keep in-progress typed values (``.01``, ``1 000.``) as-is.
            if any(ch in value for ch in (" ", "\u00a0")) or value.lstrip().startswith((".", ",")):
                return value
        try:
            places = self.decimal_places if self.decimal_places is not None else 2
            return format_uzs_spaced(value, max_places=places)
        except Exception:  # noqa: BLE001
            return value

    def to_python(self, value):
        if value in self.empty_values:
            return None
        try:
            parsed = parse_uzs_amount(value)
        except Exception as exc:  # noqa: BLE001
            raise forms.ValidationError(self.error_messages["invalid"], code="invalid") from exc
        return super().to_python(parsed)


class SpendGiftTierForm(forms.ModelForm):
    """Edit threshold in UZS; unlock still stores ``threshold_usd`` (synced via FX)."""

    threshold_uzs = SpacedUzsDecimalField(
        label=_("Threshold (UZS)"),
        required=False,
        min_value=Decimal("0"),
        decimal_places=2,
        max_digits=18,
        help_text="",
        widget=UnfoldAdminTextInputWidget(
            attrs={
                "autocomplete": "off",
                "inputmode": "decimal",
                "data-starpay-uzs-format": "1",
            }
        ),
    )
    fx_usd_uzs_rate = forms.DecimalField(required=False, widget=forms.HiddenInput)
    fx_last_threshold = forms.CharField(required=False, widget=forms.HiddenInput, initial="uzs")

    class Meta:
        model = SpendGiftTier
        fields = (
            "telegram_gift",
            "threshold_usd",
            "threshold_uzs",
            "is_enabled",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .fx import get_usd_uzs_rate
        from .services import get_or_create_app_config

        if "telegram_gift" in self.fields:
            self.fields["telegram_gift"].label = _("Gift")
            self.fields["telegram_gift"].help_text = ""
        if "is_enabled" in self.fields:
            self.fields["is_enabled"].label = _("Active_f")
            self.fields["is_enabled"].help_text = ""
        if "threshold_usd" in self.fields:
            self.fields["threshold_usd"].widget = forms.HiddenInput()
            self.fields["threshold_usd"].label = ""
            self.fields["threshold_usd"].help_text = ""
            self.fields["threshold_usd"].required = False
        if "threshold_uzs" in self.fields:
            self.fields["threshold_uzs"].label = _("Threshold (UZS)")
            self.fields["threshold_uzs"].help_text = ""
        rate = get_usd_uzs_rate(get_or_create_app_config().usd_uzs_rate)
        self.fields["fx_usd_uzs_rate"].initial = rate
        if self.instance and self.instance.pk and not self.is_bound:
            usd = Decimal(self.instance.threshold_usd or 0)
            uzs = Decimal(self.instance.threshold_uzs or 0)
            if uzs > 0:
                self.initial["threshold_uzs"] = format_uzs_spaced(uzs)
            elif usd > 0 and rate > 0:
                self.initial["threshold_uzs"] = format_uzs_spaced((usd * rate).quantize(Decimal("0.01")))
            if usd > 0:
                self.initial["threshold_usd"] = usd.quantize(Decimal("0.000001"))

    def clean(self):
        cleaned = super().clean()
        from .fx import get_usd_uzs_rate
        from .services import get_or_create_app_config

        rate = cleaned.get("fx_usd_uzs_rate")
        try:
            rate = Decimal(rate) if rate is not None else Decimal("0")
        except Exception:  # noqa: BLE001
            rate = Decimal("0")
        if rate <= 0:
            rate = get_usd_uzs_rate(get_or_create_app_config().usd_uzs_rate)
        if rate <= 0:
            rate = Decimal("12500")

        last = (cleaned.get("fx_last_threshold") or "").strip().lower() or "uzs"
        try:
            usd = Decimal(cleaned.get("threshold_usd") if cleaned.get("threshold_usd") is not None else 0)
        except Exception:  # noqa: BLE001
            usd = Decimal("0")
        try:
            uzs = Decimal(cleaned.get("threshold_uzs") if cleaned.get("threshold_uzs") is not None else 0)
        except Exception:  # noqa: BLE001
            uzs = Decimal("0")

        # Prefer UZS entry on this form; keep USD in sync for unlock math.
        if last == "usd" and usd > 0:
            cleaned["threshold_usd"] = usd.quantize(Decimal("0.000001"))
            cleaned["threshold_uzs"] = (usd * rate).quantize(Decimal("0.01"))
        elif uzs > 0:
            cleaned["threshold_usd"] = (uzs / rate).quantize(Decimal("0.000001"))
            cleaned["threshold_uzs"] = uzs.quantize(Decimal("0.01"))
        elif usd > 0:
            cleaned["threshold_usd"] = usd.quantize(Decimal("0.000001"))
            cleaned["threshold_uzs"] = (usd * rate).quantize(Decimal("0.01"))

        if Decimal(cleaned.get("threshold_usd") or 0) <= 0:
            self.add_error("threshold_uzs", _("Threshold must be greater than zero."))
        return cleaned


@admin.register(SpendGiftTier, site=admin_site)
class SpendGiftTierAdmin(UnfoldModelAdmin):
    form = SpendGiftTierForm
    list_display = (
        "gift_display",
        "threshold_display",
        "active_display",
    )
    list_display_links = ("gift_display",)
    list_filter = ("is_enabled",)
    search_fields = (
        "telegram_gift__gift_id",
        "telegram_gift__title_en",
        "telegram_gift__title_ru",
    )
    autocomplete_fields = ("telegram_gift",)
    ordering = ("threshold_usd", "sort_order")
    fields = (
        "telegram_gift",
        "threshold_uzs",
        "threshold_usd",
        "fx_usd_uzs_rate",
        "fx_last_threshold",
        "is_enabled",
    )

    class Media:
        js = ("core/js/admin_uzs_amount.js", "core/js/admin_fixed_price_fx.js")

    @admin.display(description=_("Gift"), ordering="telegram_gift")
    def gift_display(self, obj: SpendGiftTier | None = None):
        if obj is None or not obj.telegram_gift_id:
            return "—"
        return obj.telegram_gift

    @admin.display(description=_("Threshold"), ordering="threshold_uzs")
    def threshold_display(self, obj: SpendGiftTier | None = None):
        if obj is None:
            return "—"
        return f"{format_uzs_spaced(obj.threshold_uzs)} {_('sum')}"

    @admin.display(description=_("Active_f"), boolean=True, ordering="is_enabled")
    def active_display(self, obj: SpendGiftTier | None = None):
        return bool(obj.is_enabled) if obj is not None else False


@admin.register(PrizeSlotConfig, site=admin_site)
class PrizeSlotConfigAdmin(UnfoldModelAdmin):
    list_display = (
        "board_display",
        "place_display",
        "reward_display",
        "active_display",
    )
    list_filter = ("board", "kind", "is_active")
    list_select_related = ("telegram_gift", "nft_asset")
    search_fields = ("telegram_gift__gift_id", "nft_asset__slug")
    autocomplete_fields = ("telegram_gift", "nft_asset")
    ordering = ("board", "place")
    fields = (
        "board",
        "place",
        "kind",
        "stars_amount",
        "premium_months",
        "telegram_gift",
        "nft_asset",
        "is_active",
    )

    class Media:
        js = ("core/js/admin_prize_slot_form.js",)

    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj, change=change, **kwargs)
        labels = {
            "board": _("Leaderboard"),
            "place": _("Place"),
            "kind": _("Reward"),
            "stars_amount": _("Quantity"),
            "premium_months": _("Period"),
            "telegram_gift": _("Gift"),
            "nft_asset": _("NFT"),
            "is_active": _("Active_f"),
        }
        for name, label in labels.items():
            if name in form.base_fields:
                form.base_fields[name].label = label
                form.base_fields[name].help_text = ""
        return form

    def _gift_cover_url(self, gift: TelegramGift | None) -> str | None:
        if gift is None:
            return None
        from .prize_leaderboard import _gift_image_url

        url = _gift_image_url(gift)
        if url:
            return url
        from .gift_media_proxy import gift_proxy_preview_path

        return gift_proxy_preview_path(gift.gift_id)

    def _nft_cover_url(self, asset: NftAsset | None) -> str | None:
        if asset is None:
            return None
        from .prize_leaderboard import _nft_image_url

        url = _nft_image_url(asset)
        if url:
            return url
        from .telethon_nft import fragment_nft_preview_url

        return fragment_nft_preview_url(asset.slug) or None

    @admin.display(description=_("Leaderboard"), ordering="board")
    def board_display(self, obj: PrizeSlotConfig | None = None):
        if obj is None:
            return "—"
        return obj.get_board_display()

    @admin.display(description=_("Place"), ordering="place")
    def place_display(self, obj: PrizeSlotConfig | None = None):
        if obj is None:
            return "—"
        return obj.get_place_display()

    @admin.display(description=_("Reward"), ordering="kind")
    def reward_display(self, obj: PrizeSlotConfig | None = None):
        if obj is None:
            return "—"
        if obj.kind == PrizeSlotConfig.KIND_STARS:
            from .admin_stars import stars_amount_html

            return stars_amount_html(obj.stars_amount)
        if obj.kind == PrizeSlotConfig.KIND_PREMIUM:
            months = int(obj.premium_months or 0)
            if months not in {3, 6, 12}:
                return "—"
            return _("%(months)s mo Premium") % {"months": months}
        if obj.kind == PrizeSlotConfig.KIND_GIFT:
            url = self._gift_cover_url(obj.telegram_gift)
            if not url:
                return "—"
            return format_html(
                '<img src="{}" alt="" '
                'style="width:40px;height:40px;object-fit:contain;border-radius:8px;" '
                'loading="lazy" />',
                url,
            )
        if obj.kind == PrizeSlotConfig.KIND_NFT:
            url = self._nft_cover_url(obj.nft_asset)
            if not url:
                title = (getattr(obj.nft_asset, "title", None) or getattr(obj.nft_asset, "slug", None) or "").strip()
                return title or "—"
            return format_html(
                '<img src="{}" alt="" '
                'style="width:40px;height:40px;object-fit:contain;border-radius:8px;" '
                'loading="lazy" referrerpolicy="no-referrer" />',
                url,
            )
        return "—"

    @admin.display(description=_("Active_f"), boolean=True, ordering="is_active")
    def active_display(self, obj: PrizeSlotConfig | None = None):
        return bool(obj.is_active) if obj is not None else False


@admin.register(PrizeContestWeek, site=admin_site)
class PrizeContestWeekAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "week_key_display",
        "starts_at_display",
        "ends_at_display",
        "status_display",
    )
    list_display_links = ("week_key_display",)
    list_filter = ("board", "status")
    search_fields = ("week_key",)
    ordering = ("-starts_at",)
    readonly_fields = (
        "week_key_display",
        "starts_at_display",
        "ends_at_display",
        "status_display",
    )
    fields = (
        "week_key_display",
        "starts_at_display",
        "ends_at_display",
        "status_display",
    )

    @admin.display(description=_("Week"), ordering="week_key")
    def week_key_display(self, obj: PrizeContestWeek | None = None):
        if obj is None:
            return "—"
        label = obj.week_key or "—"
        board = (getattr(obj, "board", None) or "").strip()
        if board and board != PrizeContestWeek.BOARD_BUYERS:
            return f"{label} ({board})"
        return label

    @admin.display(description=_("Started"), ordering="starts_at")
    def starts_at_display(self, obj: PrizeContestWeek | None = None):
        if obj is None or not obj.starts_at:
            return "—"
        return obj.starts_at

    @admin.display(description=_("Ended"), ordering="ends_at")
    def ends_at_display(self, obj: PrizeContestWeek | None = None):
        if obj is None or not obj.ends_at:
            return "—"
        return obj.ends_at

    @admin.display(description=_("Status"), ordering="status")
    def status_display(self, obj: PrizeContestWeek | None = None):
        if obj is None:
            return "—"
        if obj.status == PrizeContestWeek.STATUS_OPEN:
            return status_badge("active", label=str(_("Active_f")))
        return status_badge("completed", label=str(_("Finished")))


@admin.register(PrizeAward, site=admin_site)
class PrizeAwardAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "contest_week",
        "place",
        "user",
        "kind",
        "stars_amount",
        "premium_months",
        "status",
        "updated_at",
    )
    list_filter = ("status", "kind", "premium_months")
    search_fields = ("idempotency_key", "user__telegram_username", "user__id")
    autocomplete_fields = ("user", "contest_week", "telegram_gift", "nft_asset")
    ordering = ("-created_at",)
    readonly_fields = (
        "contest_week",
        "user",
        "place",
        "total_spent",
        "kind",
        "stars_amount",
        "premium_months",
        "telegram_gift",
        "nft_asset",
        "status",
        "idempotency_key",
        "reward_ledger_entry",
        "user_gift",
        "user_nft",
        "failure_code",
        "failure_reason",
        "created_at",
        "updated_at",
    )


@admin.register(UserGift, site=admin_site)
class UserGiftAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("user", "telegram_gift", "source", "status", "created_at")
    list_filter = ("source", "status")
    search_fields = ("user__telegram_username", "telegram_gift__gift_id", "id")
    autocomplete_fields = ("user", "telegram_gift")
    ordering = ("-created_at",)


@admin.register(SpendGiftClaim, site=admin_site)
class SpendGiftClaimAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "number",
        "status_badge",
        "user",
        "tier",
        "gift_title",
        "claim_date",
        "recipient",
        "spent_usd_at_claim",
        "failure_code",
        "created_at",
    )
    list_filter = ("status", "claim_date")
    search_fields = (
        "number",
        "recipient",
        "user__username",
        "user__telegram_username",
        "user__telegram_id",
        "id",
        "provider_ref",
        "failure_code",
    )
    date_hierarchy = "created_at"
    readonly_fields = (
        "id",
        "number",
        "user",
        "tier",
        "telegram_gift",
        "claim_date",
        "status",
        "recipient",
        "recipient_telegram_id",
        "anonymous",
        "message",
        "spent_usd_at_claim",
        "threshold_usd",
        "failure_code",
        "failure_reason",
        "provider_ref",
        "metadata",
        "created_at",
        "completed_at",
        "updated_at",
    )
    actions_detail = [
        "claim_process",
        "claim_mark_complete",
        "claim_cancel",
    ]

    @admin.display(description=_("Status"), ordering="status")
    def status_badge(self, obj: SpendGiftClaim):
        return status_badge(obj.status)

    @admin.display(description=_("Gift"))
    def gift_title(self, obj: SpendGiftClaim):
        gift = obj.telegram_gift
        if not gift:
            return "—"
        return (gift.title_en or gift.gift_id or "—")[:48]

    def get_actions_detail(self, request, object_id):
        obj = self.get_object(request, object_id)
        if not obj:
            return []
        by_status: dict[str, set[str]] = {
            SpendGiftClaim.STATUS_PENDING: {
                "claim_process",
                "claim_mark_complete",
                "claim_cancel",
            },
            SpendGiftClaim.STATUS_SUBMITTING: {
                "claim_process",
                "claim_mark_complete",
                "claim_cancel",
            },
            SpendGiftClaim.STATUS_FAILED: {
                "claim_process",
                "claim_mark_complete",
                "claim_cancel",
            },
            SpendGiftClaim.STATUS_COMPLETED: set(),
            SpendGiftClaim.STATUS_CANCELLED: set(),
        }
        keep = by_status.get(obj.status, set())
        actions = list(super().get_actions_detail(request, object_id))
        return [a for a in actions if _unfold_action_name(a) in keep]

    def _claim_redirect(self, object_id):
        opts = self.model._meta
        return HttpResponseRedirect(
            reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[object_id])
        )

    @action(description=_("Process"))
    def claim_process(self, request, object_id):
        """Requeue Celery Telethon delivery."""
        from .spend_gift_rewards import admin_process_spend_gift_claim

        try:
            result = admin_process_spend_gift_claim(claim_id=str(object_id))
            if result.get("already_done"):
                messages.info(request, _("Claim already completed."))
            elif result.get("queued"):
                messages.success(request, _("Claim queued for processing."))
            else:
                messages.success(request, _("Claim processed."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_process_spend_gift_claim failed claim=%s", object_id)
            messages.error(request, _("Process failed: %(error)s") % {"error": exc})
        return self._claim_redirect(object_id)

    @action(description=_("Mark as complete"))
    def claim_mark_complete(self, request, object_id):
        """Force completed — admin already sent the gift manually (no Telethon)."""
        from .spend_gift_rewards import admin_mark_spend_gift_claim_complete

        try:
            result = admin_mark_spend_gift_claim_complete(claim_id=str(object_id))
            if result.get("already_done"):
                messages.info(request, _("Claim already completed."))
            else:
                messages.success(request, _("Claim marked complete."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_mark_spend_gift_claim_complete failed claim=%s", object_id)
            messages.error(request, _("Mark complete failed: %(error)s") % {"error": exc})
        return self._claim_redirect(object_id)

    @action(description=_("Cancel"))
    def claim_cancel(self, request, object_id):
        """Cancel claim and free the daily reward slot."""
        from .spend_gift_rewards import admin_cancel_spend_gift_claim

        try:
            result = admin_cancel_spend_gift_claim(claim_id=str(object_id))
            if result.get("already_done"):
                messages.info(request, _("Claim already cancelled."))
            else:
                messages.success(request, _("Claim cancelled — user can claim again today."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_cancel_spend_gift_claim failed claim=%s", object_id)
            messages.error(request, _("Cancel failed: %(error)s") % {"error": exc})
        return self._claim_redirect(object_id)


@admin.register(CollectibleGiftListing, site=admin_site)
class CollectibleGiftListingAdmin(HiddenBroadcastAdminMixin, UnfoldModelAdmin):
    # Legacy NFT catalog admin — archived (NFT_CATALOG_ARCHIVED); code kept for revive.
    list_display = (
        "slug",
        "title",
        "num",
        "stars_price",
        "is_listed",
        "base_gift_id",
        "synced_at",
    )
    list_filter = ("is_listed",)
    search_fields = ("slug", "title", "collection_name", "model", "backdrop", "symbol")
    readonly_fields = (
        "slug",
        "base_gift_id",
        "num",
        "title",
        "collection_name",
        "stars_price",
        "model",
        "backdrop",
        "symbol",
        "attributes_json",
        "telegram_url",
        "media_revision",
        "synced_at",
        "created_at",
        "updated_at",
        "preview_html",
    )
    # Archived catalog — keep sync helpers, hide admin action buttons.
    actions = []
    actions_list = []
    fieldsets = (
        (
            _("Listing"),
            {
                "fields": (
                    "slug",
                    "title",
                    "collection_name",
                    "num",
                    "stars_price",
                    "is_listed",
                    "telegram_url",
                    "preview_html",
                )
            },
        ),
        (
            _("Attributes"),
            {"fields": ("model", "backdrop", "symbol", "base_gift_id", "attributes_json")},
        ),
        (
            _("Media"),
            {"fields": ("media_revision", "synced_at", "created_at", "updated_at")},
        ),
    )

    @admin.display(description=_("Preview"))
    def preview_html(self, obj=None):
        if not obj:
            return "—"
        from .telethon_nft import fragment_nft_preview_url

        url = fragment_nft_preview_url(obj.slug)
        return format_html(
            '<img src="{}" alt="" style="max-height:96px;border-radius:8px;" loading="lazy" referrerpolicy="no-referrer" />',
            url,
        )

    def _run_nft_sync(self, request):
        from .nft_sync import sync_collectible_nfts

        try:
            result = sync_collectible_nfts(force=True)
        except Exception as exc:  # noqa: BLE001
            messages.error(request, _("Sync failed: %(error)s") % {"error": exc})
            return
        if not result.get("ok"):
            messages.warning(request, _("Sync skipped: %(reason)s") % {"reason": result})
            return
        messages.success(request, _("NFT catalog synced: %(result)s") % {"result": result})

    @admin.action(description=_("Sync NFT catalog from Telegram"))
    def sync_nfts_now(self, request, queryset):
        del queryset
        self._run_nft_sync(request)

    @action(description=_("Sync NFT catalog from Telegram"))
    def sync_nfts_list(self, request):
        self._run_nft_sync(request)
        return HttpResponseRedirect(reverse("admin:core_collectiblegiftlisting_changelist"))


@admin.register(NftAsset, site=admin_site)
class NftAssetAdmin(UnfoldModelAdmin):
    list_display = ("slug", "title", "num", "collection_name", "updated_at")
    search_fields = ("slug", "title", "collection_name", "model", "backdrop", "symbol")
    readonly_fields = ("slug", "created_at", "updated_at")


@admin.register(UserNft, site=admin_site)
class UserNftAdmin(UnfoldModelAdmin):
    list_display = (
        "slug_display",
        "status",
        "is_frozen",
        "owner",
        "list_price_stars",
        "deposited_from_telegram_id",
        "updated_at",
    )
    list_filter = ("status", "is_frozen")
    search_fields = (
        "asset__slug",
        "asset__title",
        "owner__telegram_username",
        "owner__telegram_id",
        "deposited_from_telegram_id",
        "admin_note",
    )
    raw_id_fields = ("asset", "owner", "reserved_order")
    readonly_fields = ("created_at", "updated_at", "deposited_at", "listed_at", "withdrawn_at")
    fields = (
        "asset",
        "owner",
        "status",
        "is_frozen",
        "list_price_stars",
        "pre_reserve_status",
        "reserved_order",
        "deposited_from_telegram_id",
        "admin_note",
        "metadata",
        "deposited_at",
        "listed_at",
        "withdrawn_at",
        "created_at",
        "updated_at",
    )
    actions = [
        "bulk_force_inventory",
        "bulk_freeze",
        "bulk_unfreeze",
        "bulk_force_withdrawn",
    ]
    actions_detail = [
        "nft_transfer",
        "nft_seize",
        "nft_release_reservation",
        "nft_restore_inventory",
        "nft_restore_withdrawn",
        "nft_force_list",
    ]

    @admin.display(description=_("Slug"))
    def slug_display(self, obj=None):
        return obj.asset.slug if obj and obj.asset_id else "—"

    def _nft_change_redirect(self, obj):
        return HttpResponseRedirect(reverse("admin:core_usernft_change", args=[obj.pk]))

    def _admin_username(self, request) -> str:
        return getattr(request.user, "username", "") or ""

    @admin.action(description=_("Force → inventory (unlist)"))
    def bulk_force_inventory(self, request, queryset):
        from .nft_inventory_admin import admin_force_nft_to_inventory

        n = 0
        admin_username = self._admin_username(request)
        for row in queryset.select_related("asset"):
            try:
                admin_force_nft_to_inventory(row, admin_username=admin_username, note="bulk action")
                n += 1
            except ClientError:
                continue
        messages.success(request, _("Moved to inventory: %(n)s") % {"n": n})

    @admin.action(description=_("Freeze NFT"))
    def bulk_freeze(self, request, queryset):
        from .nft_inventory_admin import admin_set_nft_frozen

        n = 0
        admin_username = self._admin_username(request)
        for row in queryset.select_related("asset"):
            admin_set_nft_frozen(row, frozen=True, admin_username=admin_username, note="bulk freeze")
            n += 1
        messages.success(request, _("Frozen: %(n)s") % {"n": n})

    @admin.action(description=_("Unfreeze NFT"))
    def bulk_unfreeze(self, request, queryset):
        from .nft_inventory_admin import admin_set_nft_frozen

        n = 0
        admin_username = self._admin_username(request)
        for row in queryset.select_related("asset"):
            admin_set_nft_frozen(row, frozen=False, admin_username=admin_username, note="bulk unfreeze")
            n += 1
        messages.success(request, _("Unfrozen: %(n)s") % {"n": n})

    @admin.action(description=_("Force mark withdrawn"))
    def bulk_force_withdrawn(self, request, queryset):
        from .models import UserNft as UN
        from .nft_inventory import cancel_pending_orders_for_slug

        n = 0
        now = timezone.now()
        for row in queryset.select_related("asset"):
            if row.status == UN.STATUS_WITHDRAWN:
                continue
            cancel_pending_orders_for_slug(row.asset.slug, reason="admin_force_withdrawn")
            row.status = UN.STATUS_WITHDRAWN
            row.withdrawn_at = now
            row.reserved_order = None
            row.is_frozen = False
            meta = dict(row.metadata or {})
            meta["admin_force_withdrawn"] = now.isoformat()
            row.metadata = meta
            row.save(
                update_fields=[
                    "status",
                    "withdrawn_at",
                    "reserved_order",
                    "is_frozen",
                    "metadata",
                    "updated_at",
                ]
            )
            n += 1
        messages.success(request, _("Marked withdrawn: %(n)s") % {"n": n})

    def _nft_action_form(self, request, object_id, *, title: str, form_class, handler):
        obj = self.get_object(request, object_id)
        if obj is None:
            messages.error(request, _("NFT not found"))
            return HttpResponseRedirect(reverse("admin:core_usernft_changelist"))
        if not self.has_change_permission(request, obj):
            messages.error(request, _("Permission denied"))
            return self._nft_change_redirect(obj)

        admin_username = self._admin_username(request)
        if request.method == "POST":
            form = form_class(request.POST)
            if form.is_valid():
                try:
                    handler(obj, form, admin_username)
                    return self._nft_change_redirect(obj)
                except ClientError as exc:
                    messages.error(request, exc.client_message)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("admin_nft_action_failed nft=%s", obj.pk)
                    messages.error(request, _("Action failed: %(error)s") % {"error": exc})
        else:
            form = form_class()

        admin_form = admin.helpers.AdminForm(form, [(None, {"fields": list(form.fields.keys())})], {})
        context = {
            **self.admin_site.each_context(request),
            "title": title,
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

    @action(description=_("Transfer to user"))
    def nft_transfer(self, request, object_id):
        from .nft_inventory_admin import admin_transfer_nft, resolve_admin_target_user

        def handler(obj, form, admin_username):
            raw = (form.cleaned_data.get("target_user") or "").strip()
            if not raw:
                raise ClientError("INVALID_USER", "Target user is required", 400)
            to_user = resolve_admin_target_user(raw)
            admin_transfer_nft(
                obj,
                to_user=to_user,
                admin_username=admin_username,
                note=form.cleaned_data.get("note") or "",
            )
            messages.success(request, _("NFT transferred to %(user)s") % {"user": to_user})

        return self._nft_action_form(
            request,
            object_id,
            title=_("Transfer NFT"),
            form_class=AdminNftTransferForm,
            handler=handler,
        )

    @action(description=_("Seize (remove owner)"))
    def nft_seize(self, request, object_id):
        from .nft_inventory_admin import admin_seize_nft

        def handler(obj, _form, admin_username):
            admin_seize_nft(obj, admin_username=admin_username, note=_form.cleaned_data.get("note") or "")
            messages.success(request, _("NFT seized — owner cleared"))

        return self._nft_action_form(
            request,
            object_id,
            title=_("Seize NFT"),
            form_class=AdminNftNoteForm,
            handler=handler,
        )

    @action(description=_("Release reservation"))
    def nft_release_reservation(self, request, object_id):
        from .nft_inventory_admin import admin_release_nft_reservation

        def handler(obj, _form, admin_username):
            admin_release_nft_reservation(
                obj,
                admin_username=admin_username,
                note=_form.cleaned_data.get("note") or "",
            )
            messages.success(request, _("Reservation released"))

        return self._nft_action_form(
            request,
            object_id,
            title=_("Release reservation"),
            form_class=AdminNftNoteForm,
            handler=handler,
        )

    @action(description=_("Restore → inventory"))
    def nft_restore_inventory(self, request, object_id):
        from .nft_inventory_admin import admin_force_nft_to_inventory

        def handler(obj, _form, admin_username):
            admin_force_nft_to_inventory(
                obj,
                admin_username=admin_username,
                note=_form.cleaned_data.get("note") or "",
            )
            messages.success(request, _("NFT restored to inventory"))

        return self._nft_action_form(
            request,
            object_id,
            title=_("Restore to inventory"),
            form_class=AdminNftNoteForm,
            handler=handler,
        )

    @action(description=_("Restore withdrawn → user"))
    def nft_restore_withdrawn(self, request, object_id):
        from .nft_inventory_admin import admin_restore_withdrawn_nft, resolve_admin_target_user

        def handler(obj, form, admin_username):
            to_user = obj.owner
            if to_user is None:
                raw = (form.cleaned_data.get("target_user") or "").strip()
                if not raw:
                    raise ClientError("INVALID_USER", "Target user is required", 400)
                to_user = resolve_admin_target_user(raw)
            admin_restore_withdrawn_nft(
                obj,
                to_user=to_user,
                admin_username=admin_username,
                note=form.cleaned_data.get("note") or "",
            )
            messages.success(request, _("Withdrawn NFT restored for %(user)s") % {"user": to_user})

        return self._nft_action_form(
            request,
            object_id,
            title=_("Restore withdrawn NFT"),
            form_class=AdminNftTransferForm,
            handler=handler,
        )

    @action(description=_("Force list for sale"))
    def nft_force_list(self, request, object_id):
        from .nft_inventory_admin import admin_force_list_nft

        def handler(obj, form, admin_username):
            admin_force_list_nft(
                obj,
                price_stars=int(form.cleaned_data["price_stars"]),
                admin_username=admin_username,
                note=form.cleaned_data.get("note") or "",
            )
            messages.success(request, _("NFT force-listed"))

        return self._nft_action_form(
            request,
            object_id,
            title=_("Force list NFT"),
            form_class=AdminNftForceListForm,
            handler=handler,
        )


@admin.register(UserNftEvent, site=admin_site)
class UserNftEventAdmin(UnfoldModelAdmin):
    list_display = ("slug", "kind", "user", "created_at")
    list_filter = ("kind",)
    search_fields = ("slug", "user__telegram_username", "user__telegram_id")
    raw_id_fields = ("user", "asset")
    readonly_fields = ("user", "asset", "slug", "kind", "payload", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


def _wallet_usdt_amount_widget() -> UnfoldAdminTextInputWidget:
    return UnfoldAdminTextInputWidget(
        attrs={
            "autocomplete": "off",
            "inputmode": "decimal",
            "data-starpay-uzs-format": "1",
            "spellcheck": "false",
        }
    )


class WalletForm(forms.ModelForm):
    mnemonic = forms.CharField(
        label=_("Mnemonic"),
        required=False,
        help_text="",
        widget=UnfoldAdminTextareaWidget(attrs={"rows": 3, "autocomplete": "off"}),
    )
    address = forms.ChoiceField(
        label=_("Address"),
        required=False,
        choices=(),
        help_text="",
        widget=UnfoldAdminSelectWidget(),
    )
    fragment_phone = UzPhoneField(label=_("Phone"), required=False)
    binance_usdt_min_threshold = SpacedUzsDecimalField(
        label=_("Top-up when below"),
        required=False,
        min_value=Decimal("0"),
        decimal_places=6,
        max_digits=18,
        help_text="",
        widget=_wallet_usdt_amount_widget(),
    )
    binance_usdt_topup_amount = SpacedUzsDecimalField(
        label=_("Amount per top-up"),
        required=False,
        min_value=Decimal("0"),
        decimal_places=6,
        max_digits=18,
        help_text="",
        widget=_wallet_usdt_amount_widget(),
    )

    class Meta:
        model = Wallet
        fields = (
            "address",
            "swap_execution_enabled",
            "fragment_phone",
            "binance_topup_enabled",
            "binance_usdt_min_threshold",
            "binance_usdt_topup_amount",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        posted = (self.data.get("mnemonic") or "").strip() if self.data else ""
        stored = self.instance.mnemonic if self.instance and self.instance.pk else ""
        mnemonic_for_choices = posted or stored
        if stored and not posted:
            self.fields["mnemonic"].widget.attrs["placeholder"] = "••••••••••••••••••••••••••••••••"
        for field in self.fields.values():
            field.help_text = ""
        if "swap_execution_enabled" in self.fields:
            self.fields["swap_execution_enabled"].label = _("Active_f")
        if "fragment_phone" in self.fields:
            self.fields["fragment_phone"].label = _("Phone")
        choices = address_choices(mnemonic_for_choices) if mnemonic_for_choices else []
        self.fields["address"].choices = choices
        if self.instance and self.instance.address:
            self.fields["address"].initial = self.instance.address
        elif choices:
            self.fields["address"].initial = choices[0][0]
        if self.instance and self.instance.pk and not self.is_bound:
            if self.instance.fragment_phone:
                self.initial["fragment_phone"] = format_uz_phone_national(self.instance.fragment_phone)
            for name in ("binance_usdt_min_threshold", "binance_usdt_topup_amount"):
                raw = getattr(self.instance, name, None)
                if raw is None or raw == "":
                    continue
                try:
                    self.initial[name] = format_uzs_spaced(raw, max_places=6)
                except Exception:  # noqa: BLE001
                    pass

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

        enabled = bool(cleaned.get("binance_topup_enabled"))
        threshold = cleaned.get("binance_usdt_min_threshold")
        amount = cleaned.get("binance_usdt_topup_amount")
        if enabled or threshold is not None or amount is not None:
            from .binance_topup import validate_topup_amounts
            from .exceptions import ClientError as AppClientError

            try:
                validate_topup_amounts(
                    threshold=Decimal(str(threshold or 0)),
                    amount=Decimal(str(amount or 0)),
                )
            except AppClientError as exc:
                raise ValidationError(exc.client_message) from exc
        if enabled:
            from . import binance_client

            if not binance_client.credentials_configured():
                raise ValidationError(
                    _("Set BINANCE_API_KEY and BINANCE_API_SECRET in .env before enabling auto top-up.")
                )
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
    list_display = (
        "id",
        "address_masked",
        "wallet_version",
        "swap_execution_enabled",
        "binance_topup_enabled",
        "updated_at",
    )

    class Media:
        js = (
            "core/js/admin_uzs_amount.js",
            "core/js/admin_uz_phone.js",
        )
        css = {"all": ("core/css/admin_uz_phone.css",)}
    readonly_fields = (
        "fragment_status",
        "fragment_activity",
        "fragment_balance",
        "fragment_controls",
        "binance_network_display",
        "binance_asset_display",
        "binance_env_status",
        "binance_balance",
        "binance_controls",
    )
    exclude = (
        "wallet_version",
        "fragment_authenticated_at",
        "binance_topup_status",
        "binance_last_withdraw_id",
        "binance_pending_withdraw_id",
        "binance_pending_amount",
        "binance_last_topup_at",
        "binance_awaiting_credit_until",
        "created_at",
        "updated_at",
    )
    # Detail action URLs stay registered; buttons render inside fieldsets.
    actions_detail = [
        "authenticate_fragment",
        "check_fragment",
        "logout_fragment",
        "check_binance_topup",
        "topup_binance_usdt",
    ]
    fieldsets = (
        (
            _("Fragment"),
            {
                "fields": (
                    "swap_execution_enabled",
                    "fragment_phone",
                    "fragment_status",
                    "fragment_activity",
                    "fragment_balance",
                    "fragment_controls",
                ),
            },
        ),
        (
            _("TON wallet"),
            {
                "fields": ("mnemonic", "address"),
            },
        ),
        (
            _("Binance"),
            {
                "fields": (
                    "binance_topup_enabled",
                    "binance_usdt_min_threshold",
                    "binance_usdt_topup_amount",
                    "binance_network_display",
                    "binance_asset_display",
                    "binance_env_status",
                    "binance_balance",
                    "binance_controls",
                ),
            },
        ),
    )

    def get_actions_detail(self, request, object_id):
        del request, object_id
        return []

    @staticmethod
    def _wallet_control_buttons(obj, buttons: tuple[tuple[str, str], ...]):
        items = [
            (reverse(f"admin:core_wallet_{action_name}", args=[obj.pk]), label)
            for action_name, label in buttons
        ]
        return format_html(
            '<div class="flex flex-wrap gap-2">{}</div>',
            format_html_join(
                "",
                (
                    '<a href="{}" class="inline-flex items-center rounded-default '
                    "border border-base-200 bg-white px-3 py-2 text-sm "
                    "hover:text-primary-600 dark:border-base-700 dark:bg-base-900 "
                    'dark:hover:text-primary-500">{}</a>'
                ),
                items,
            ),
    )

    @admin.display(description=_("Address"))
    def address_masked(self, obj=None):
        return mask_ton_address(obj.address) if obj else ""

    @admin.display(description=_("Status"))
    def fragment_status(self, obj=None):
        if obj is None or not obj.mnemonic or not obj.fragment_cookies:
            return status_badge("inactive", label=str(_("Inactive_f")))
        return status_badge("active", label=str(_("Active_f")))

    @admin.display(description=_("Activity"))
    def fragment_activity(self, obj=None):
        from . import fragment_client

        if obj is None or not obj.mnemonic or not obj.fragment_cookies:
            return status_badge("offline", label=str(_("Offline")))
        # Prefer last Check/probe cached by Celery/admin — never live-hit Fragment on page load.
        probe = fragment_client.peek_session_probe()
        if probe is not None:
            if probe.get("ok"):
                return status_badge("online", label=str(_("Online")))
            return status_badge("offline", label=str(_("Offline")))
        # Cookies in DB, no probe yet — treat as online until Check says otherwise.
        return status_badge("online", label=str(_("Online")))

    @admin.display(description=_("Balance"))
    def fragment_balance(self, obj=None):
        from . import fragment_client

        if obj is None or not obj.mnemonic:
            return "—"
        balances = fragment_client.peek_wallet_balances()
        if not balances:
            return "—"
        gram = balances.get("balance_gram") or balances.get("balance_ton") or "0"
        return _usdt_gram_balance_text(usdt=_fragment_usdt_amount(balances), gram=gram)

    @admin.display(description="")
    def fragment_controls(self, obj=None):
        if obj is None:
            return "—"
        return self._wallet_control_buttons(
            obj,
            (
                ("topup_binance_usdt", _("Top up")),
                ("authenticate_fragment", _("Authenticate")),
                ("check_fragment", _("Check")),
                ("logout_fragment", _("Logout")),
            ),
        )

    @action(description=_("Authenticate"))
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
            fragment_client.authenticate(phone=phone.strip(), force=True)
            from .readiness import invalidate_readiness_cache

            invalidate_readiness_cache()
            messages.success(request, _("Fragment session authenticated."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("fragment_authenticate failed")
            messages.error(request, _("Authenticate failed: %(error)s") % {"error": exc})
        return HttpResponseRedirect(reverse("admin:core_wallet_change", args=[object_id]))

    @action(description=_("Check"))
    def check_fragment(self, request, object_id):
        """Probe cookies via live searchStarsRecipient (no OAuth) + wallet balances."""
        from . import fragment_client

        wallet = Wallet.objects.filter(pk=object_id).first()
        if wallet is None or not wallet.mnemonic:
            messages.error(request, _("Wallet mnemonic is not set"))
            return HttpResponseRedirect(reverse("admin:core_wallet_change", args=[object_id]))
        if not wallet.fragment_cookies:
            messages.warning(request, _("Not authenticated — use Authenticate first."))
            return HttpResponseRedirect(reverse("admin:core_wallet_change", args=[object_id]))
        try:
            from django.conf import settings as dj_settings
            from django.core.cache import cache

            cache.delete(fragment_client.WALLET_BALANCE_CACHE_KEY)
            probe = fragment_client.probe_fragment_session()
            balances = None
            try:
                balances = fragment_client.get_wallet_balances()
            except Exception:  # noqa: BLE001
                balances = None
            tonapi = "ok" if (getattr(dj_settings, "TONAPI_KEY", "") or "").strip() else "MISSING"
            usdt = _usdt_balance_label(balances) if balances else "n/a"
            ton = (
                (balances.get("balance_gram") or balances.get("balance_ton"))
                if balances
                else "n/a"
            )
            payload = {
                "usdt": usdt,
                "ton": ton,
                "tonapi": tonapi,
                "reason": (probe.get("reason") or "")[:160],
            }
            if probe.get("ok"):
                messages.success(
                    request,
                    _(
                        "Fragment session live. USDT=%(usdt)s · TON=%(ton)s · TonAPI=%(tonapi)s"
                    )
                    % payload,
                )
            elif probe.get("code") in {"FRAGMENT_BLOCKED", "FRAGMENT_ERROR"}:
                messages.warning(
                    request,
                    _(
                        "Cookies present but Fragment unreachable (%(reason)s). "
                        "USDT=%(usdt)s · TON=%(ton)s · TonAPI=%(tonapi)s"
                    )
                    % payload,
                )
            else:
                messages.error(
                    request,
                    _("Fragment session not live: %(reason)s") % payload,
                )
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("fragment_check failed")
            messages.error(request, _("Check failed: %(error)s") % {"error": exc})
        return HttpResponseRedirect(reverse("admin:core_wallet_change", args=[object_id]))

    @action(description=_("Logout"))
    def logout_fragment(self, request, object_id):
        from . import fragment_client

        try:
            fragment_client.clear_fragment_session()
            messages.success(request, _("Fragment session cleared. Authenticate again before fulfillment."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("fragment_logout failed")
            messages.error(request, _("Logout failed: %(error)s") % {"error": exc})
        return HttpResponseRedirect(reverse("admin:core_wallet_change", args=[object_id]))

    @admin.display(description=_("Network"))
    def binance_network_display(self, obj=None):
        del obj
        return "TON"

    @admin.display(description=_("Asset"))
    def binance_asset_display(self, obj=None):
        del obj
        return "USDT"

    @admin.display(description=_("Status"))
    def binance_env_status(self, obj=None):
        from . import binance_client

        del obj
        if binance_client.credentials_configured():
            return status_badge("active", label=str(_("Active_f")))
        return status_badge("inactive", label=str(_("Inactive_f")))

    @admin.display(description=_("Balance"))
    def binance_balance(self, obj=None):
        from . import binance_client

        del obj
        if not binance_client.credentials_configured():
            return "—"
        balances = binance_client.peek_free_balances()
        if not balances:
            return "—"
        usdt = balances.get(binance_client.USDT_COIN, Decimal("0"))
        gram = balances.get(binance_client.GRAM_COIN, Decimal("0")) + balances.get(
            binance_client.TON_COIN, Decimal("0")
        )
        return _usdt_gram_balance_text(usdt=usdt, gram=gram)

    @admin.display(description="")
    def binance_controls(self, obj=None):
        if obj is None:
            return "—"
        return self._wallet_control_buttons(
            obj,
            (("check_binance_topup", _("Check")),),
        )

    @action(description=_("Check"))
    def check_binance_topup(self, request, object_id):
        from . import binance_client
        from .binance_topup import validate_topup_amounts

        wallet = Wallet.objects.filter(pk=object_id).first()
        if wallet is None:
            messages.error(request, _("Wallet not found"))
            return HttpResponseRedirect(reverse("admin:core_wallet_change", args=[object_id]))
        if not binance_client.credentials_configured():
            messages.error(request, _("Set BINANCE_API_KEY and BINANCE_API_SECRET in .env first."))
            return HttpResponseRedirect(reverse("admin:core_wallet_change", args=[object_id]))
        try:
            validate_topup_amounts(
                threshold=wallet.binance_usdt_min_threshold,
                amount=wallet.binance_usdt_topup_amount,
            )
            net = binance_client.get_usdt_ton_network()
            travel = binance_client.travel_rule_required()
            balances = net.get("balances") or {}
            fee = net["withdraw_fee"]
            gross = binance_client.gross_withdraw_for_net(
                net=wallet.binance_usdt_topup_amount,
                fee=fee,
                integer_multiple=net["withdraw_integer_multiple"],
                withdraw_min=net["withdraw_min"],
            )
            messages.success(
                request,
                _(
                    "Binance USDT/TON: withdraw=%(enabled)s · min=%(min)s · fee=%(fee)s · "
                    "will send %(gross)s to receive %(net_amt)s · "
                    "spot USDT=%(usdt)s TON=%(ton)s UZS=%(uzs)s · Travel Rule=%(travel)s"
                )
                % {
                    "enabled": _("yes") if net["withdraw_enable"] else _("no"),
                    "min": net["withdraw_min"],
                    "fee": fee,
                    "gross": gross,
                    "net_amt": wallet.binance_usdt_topup_amount,
                    "usdt": balances.get("USDT", net["free"]),
                    "ton": balances.get("TON", "0"),
                    "uzs": balances.get("UZS", "0"),
                    "travel": _("required") if travel else _("not required"),
                },
            )
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("binance_check failed")
            messages.error(request, _("Check failed: %(error)s") % {"error": exc})
        return HttpResponseRedirect(reverse("admin:core_wallet_change", args=[object_id]))

    @action(description=_("Top up"))
    def topup_binance_usdt(self, request, object_id):
        from .binance_topup import maybe_topup_fragment_usdt

        wallet = Wallet.objects.filter(pk=object_id).first()
        if wallet is None or not wallet.binance_topup_enabled:
            messages.error(request, _("Enable Binance USDT auto top-up and save first."))
            return HttpResponseRedirect(reverse("admin:core_wallet_change", args=[object_id]))
        try:
            result = maybe_topup_fragment_usdt(force=True)
            if result.get("ok"):
                messages.success(
                    request,
                    _("Top-up: %(reason)s %(extra)s")
                    % {
                        "reason": result.get("reason") or "ok",
                        "extra": result.get("amount") or result.get("usdt") or "",
                    },
                )
            else:
                messages.error(
                    request,
                    _("Top-up failed: %(reason)s %(error)s")
                    % {
                        "reason": result.get("reason") or "error",
                        "error": result.get("error") or "",
                    },
                )
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("binance_topup_now failed")
            messages.error(request, _("Top-up failed: %(error)s") % {"error": exc})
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
        "amount_stars_display",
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

    @admin.display(description=_("Amount (STARS)"), ordering="amount_stars")
    def amount_stars_display(self, obj: ReferralReward):
        return format_stars_amount(obj.amount_stars)


@admin.register(RewardBalance, site=admin_site)
class RewardBalanceAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "user",
        "asset_symbol",
        "available_display",
        "balance_frozen_display",
        "lifetime_earned_display",
        "lifetime_withdrawn_display",
        "updated_at",
    )
    list_filter = ("asset_symbol", "user__reward_balance_frozen")
    search_fields = ("user__telegram_id", "user__username")
    date_hierarchy = "updated_at"

    @admin.display(description=_("Frozen"), boolean=True)
    def balance_frozen_display(self, obj: RewardBalance):
        return bool(getattr(obj.user, "reward_balance_frozen", False))

    @admin.display(description=_("Available"), ordering="available")
    def available_display(self, obj: RewardBalance):
        return format_stars_amount(obj.available)

    @admin.display(description=_("Lifetime earned"), ordering="lifetime_earned")
    def lifetime_earned_display(self, obj: RewardBalance):
        return format_stars_amount(obj.lifetime_earned)

    @admin.display(description=_("Lifetime withdrawn"), ordering="lifetime_withdrawn")
    def lifetime_withdrawn_display(self, obj: RewardBalance):
        return format_stars_amount(obj.lifetime_withdrawn)


@admin.register(RewardLedgerEntry, site=admin_site)
class RewardLedgerAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("id", "user", "entry_type", "asset_symbol", "amount_display", "reason", "created_at")
    list_filter = ("entry_type", "asset_symbol", "reason")
    search_fields = ("idempotency_key", "user__telegram_id", "user__username")
    date_hierarchy = "created_at"

    @admin.display(description=_("Amount"), ordering="amount")
    def amount_display(self, obj: RewardLedgerEntry):
        return format_stars_amount(obj.amount)


@admin.register(GiveawayTicketBalance, site=admin_site)
class GiveawayTicketBalanceAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "user",
        "available",
        "lifetime_earned",
        "spend_remainder_uzs",
        "updated_at",
    )
    search_fields = ("user__telegram_id", "user__username")
    date_hierarchy = "updated_at"


@admin.register(GiveawayTicketLedgerEntry, site=admin_site)
class GiveawayTicketLedgerAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "id",
        "user",
        "tickets",
        "spend_uzs",
        "remainder_before_uzs",
        "remainder_after_uzs",
        "threshold_uzs",
        "order",
        "created_at",
    )
    search_fields = ("idempotency_key", "user__telegram_id", "user__username", "order__id")
    date_hierarchy = "created_at"


@admin.register(CryptoOperation, site=admin_site)
class CryptoOperationAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "number",
        "op_type",
        "status",
        "user",
        "asset_symbol",
        "amount_display",
        "provider",
        "destination_address",
        "external_id",
        "failure_code",
        "created_at",
    )
    list_filter = ("op_type", "status", "asset_symbol", "provider")
    search_fields = ("id", "number", "external_id", "user__telegram_id", "destination_address", "failure_code")
    date_hierarchy = "created_at"
    actions_detail = [
        "cancel_operation",
        "cancel_topup",
        "mark_complete",
        "op_freeze",
        "op_unfreeze",
        "op_process",
    ]

    @admin.display(description=_("Amount"), ordering="amount")
    def amount_display(self, obj: CryptoOperation):
        return format_stars_amount(obj.amount)

    def get_actions_detail(self, request, object_id):
        obj = self.get_object(request, object_id)
        if not obj:
            return []

        if obj.op_type == CryptoOperation.OP_BALANCE_TOPUP:
            by_status: dict[str, set[str]] = {
                CryptoOperation.STATUS_PENDING: {"cancel_topup", "op_freeze", "op_process"},
                CryptoOperation.STATUS_SUBMITTING: {"op_freeze", "op_process"},
                CryptoOperation.STATUS_FROZEN: {"op_unfreeze", "cancel_topup"},
                CryptoOperation.STATUS_FAILED: {"cancel_topup", "op_process"},
                CryptoOperation.STATUS_COMPLETED: set(),
                CryptoOperation.STATUS_CANCELLED: set(),
            }
        elif obj.op_type == CryptoOperation.OP_REWARD_WITHDRAW:
            by_status = {
                CryptoOperation.STATUS_PENDING: {
                    "cancel_operation",
                    "mark_complete",
                    "op_freeze",
                    "op_process",
                },
                CryptoOperation.STATUS_SUBMITTING: {
                    "cancel_operation",
                    "mark_complete",
                    "op_freeze",
                    "op_process",
                },
                CryptoOperation.STATUS_FROZEN: {
                    "op_unfreeze",
                    "cancel_operation",
                    "mark_complete",
                },
                CryptoOperation.STATUS_FAILED: {
                    "cancel_operation",
                    "mark_complete",
                    "op_freeze",
                    "op_process",
                },
                CryptoOperation.STATUS_COMPLETED: set(),
                CryptoOperation.STATUS_CANCELLED: set(),
            }
        else:
            return []

        keep = by_status.get(obj.status)
        if not keep:
            return []

        actions = list(super().get_actions_detail(request, object_id))
        return [a for a in actions if _unfold_action_name(a) in keep]

    def _crypto_op_redirect(self, object_id):
        opts = self.model._meta
        return HttpResponseRedirect(
            reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[object_id])
        )

    @action(description=_("Freeze"))
    def op_freeze(self, request, object_id):
        from .risk.freeze import admin_freeze_op

        try:
            admin_freeze_op(operation_id=str(object_id), reason="Manually frozen by admin")
            messages.success(request, _("Operation frozen. User still sees Pending/Processing."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_freeze_op failed op=%s", object_id)
            messages.error(request, _("Freeze failed: %(error)s") % {"error": exc})
        return self._crypto_op_redirect(object_id)

    @action(description=_("Unfreeze"))
    def op_unfreeze(self, request, object_id):
        """Clear freeze only — does not credit balance or enqueue withdraw."""
        from .risk.freeze import admin_unfreeze_op

        try:
            result = admin_unfreeze_op(operation_id=str(object_id))
            messages.success(
                request,
                _(
                    "Operation unfrozen (status → %(status)s). "
                    "Use Process when ready."
                )
                % {"status": result.get("status") or "—"},
            )
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_unfreeze_op failed op=%s", object_id)
            messages.error(request, _("Unfreeze failed: %(error)s") % {"error": exc})
        return self._crypto_op_redirect(object_id)

    @action(description=_("Process"))
    def op_process(self, request, object_id):
        """Run credit / withdraw. Not allowed while frozen — Unfreeze first."""
        from .risk.freeze import admin_process_op

        try:
            op = CryptoOperation.objects.filter(pk=object_id).only("status").first()
            if op and op.status == CryptoOperation.STATUS_FROZEN:
                messages.error(
                    request,
                    _("Operation is frozen — Unfreeze first, then Process."),
                )
                return self._crypto_op_redirect(object_id)
            result = admin_process_op(operation_id=str(object_id))
            if result.get("already_done"):
                messages.info(request, _("Operation already completed."))
            elif result.get("queued"):
                messages.success(request, _("Operation queued for processing."))
            else:
                messages.success(request, _("Operation processed."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_process_op failed op=%s", object_id)
            messages.error(request, _("Process failed: %(error)s") % {"error": exc})
        return self._crypto_op_redirect(object_id)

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

    @action(description=_("Cancel top-up"))
    def cancel_topup(self, request, object_id):
        """Cancel pending balance top-up (no STARS mint). Payments cancelled locally."""
        from .balance_topup import admin_cancel_balance_topup

        try:
            result = admin_cancel_balance_topup(operation_id=str(object_id))
            if result.get("already_done"):
                messages.info(request, _("Top-up already cancelled."))
            else:
                messages.success(
                    request,
                    _("Top-up cancelled. If Click/Payme was open, reconcile any late charge manually."),
                )
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_cancel_balance_topup failed op=%s", object_id)
            messages.error(request, _("Cancel top-up failed: %(error)s") % {"error": exc})
        return self._crypto_op_redirect(object_id)

    @action(description=_("Mark as complete"))
    def mark_complete(self, request, object_id):
        """Force completed — admin already sent STARS manually (withdraw only, no refund)."""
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
    list_display = (
        "id",
        "user",
        "source_type",
        "amount_display",
        "asset_symbol",
        "status",
        "created_at",
        "claimed_at",
    )
    list_filter = ("status", "source_type", "asset_symbol")
    search_fields = ("idempotency_key", "user__telegram_id", "title")

    @admin.display(description=_("Amount"), ordering="amount")
    def amount_display(self, obj: ClaimableReward):
        return format_stars_amount(obj.amount)


@admin.register(UserRiskProfile, site=admin_site)
class UserRiskProfileAdmin(UnfoldModelAdmin):
    list_display = (
        "user",
        "risk_score",
        "risk_level",
        "risk_hold_active",
        "rehab_required",
        "successful_money_settles",
        "rehab_until_settles",
        "manual_override_level",
        "limit_bonus_bp",
        "limit_penalty_bp",
        "velocity_score",
        "amount_score",
        "account_score",
        "last_payment_at",
        "updated_at",
    )
    list_filter = ("risk_level", "manual_override_level", "risk_hold_active", "rehab_required")
    search_fields = ("user__telegram_id", "user__username", "user__telegram_username")
    actions_detail = ["clear_risk_hold", "reset_risk"]
    readonly_fields = (
        "user",
        "risk_score",
        "velocity_score",
        "payment_score",
        "account_score",
        "device_score",
        "behavior_score",
        "amount_score",
        "successful_money_settles",
        "rehab_required",
        "rehab_until_settles",
        "limit_bonus_bp",
        "limit_penalty_bp",
        "last_limit_adjust_on",
        "first_seen_at",
        "last_payment_at",
        "last_review_at",
        "risk_hold_active",
        "risk_hold_at",
        "risk_hold_code",
        "risk_hold_reason",
        "risk_hold_trigger_order",
        "risk_hold_trigger_op",
        "created_at",
        "updated_at",
    )
    fields = (
        "user",
        "risk_score",
        "risk_level",
        "manual_override_level",
        "override_reason",
        "successful_money_settles",
        "rehab_required",
        "rehab_until_settles",
        "limit_bonus_bp",
        "limit_penalty_bp",
        "last_limit_adjust_on",
        "velocity_score",
        "payment_score",
        "account_score",
        "device_score",
        "behavior_score",
        "amount_score",
        "risk_hold_active",
        "risk_hold_at",
        "risk_hold_code",
        "risk_hold_reason",
        "risk_hold_trigger_order",
        "risk_hold_trigger_op",
        "first_seen_at",
        "last_payment_at",
        "last_review_at",
        "created_at",
        "updated_at",
    )

    @action(description=_("Clear account risk hold"), url_path="clear-risk-hold")
    def clear_risk_hold(self, request, object_id):
        from .risk.freeze import clear_account_risk_hold

        profile = UserRiskProfile.objects.select_related("user").filter(pk=object_id).first()
        if not profile:
            messages.error(request, _("Profile not found"))
            return HttpResponseRedirect("../")
        result = clear_account_risk_hold(profile.user, reason="Cleared by admin")
        if result.get("cleared"):
            until = result.get("rehab_until_settles") or 0
            messages.success(
                request,
                _(
                    "Account risk hold cleared (rehab until %(until)s settles, score floor applied). "
                    "Unfreeze ≠ unlock account — unfreeze each order/op separately."
                )
                % {"until": until},
            )
        else:
            messages.warning(request, _("No active risk hold"))
        return HttpResponseRedirect("../")

    @action(description=_("Reset risk (false positive)"), url_path="reset-risk")
    def reset_risk(self, request, object_id):
        from .risk.freeze import reset_risk_profile

        profile = UserRiskProfile.objects.select_related("user").filter(pk=object_id).first()
        if not profile:
            messages.error(request, _("Profile not found"))
            return HttpResponseRedirect("../")
        reset_risk_profile(profile.user, reason="Risk reset by admin (false positive)")
        messages.success(
            request,
            _("Risk reset: hold, rehab and limit penalty removed, score → 0."),
        )
        return HttpResponseRedirect("../")


@admin.register(ActionSnapshot, site=admin_site)
class ActionSnapshotAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "captured_at",
        "kind",
        "user",
        "client_ip",
        "device_id",
        "session_id",
        "subject_type",
        "subject_id",
        "source",
    )
    list_filter = ("kind", "source")
    search_fields = (
        "user__telegram_id",
        "device_id",
        "session_id",
        "client_ip",
        "subject_id",
        "provider_ref",
    )
    date_hierarchy = "captured_at"
    readonly_fields = [f.name for f in ActionSnapshot._meta.fields]


@admin.register(RiskAssessment, site=admin_site)
class RiskAssessmentAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "id",
        "user",
        "kind",
        "decision",
        "risk_score",
        "risk_level",
        "limit_stage",
        "arm_account_hold",
        "amount_uzs",
        "reason",
        "engine_version",
        "created_at",
    )
    list_filter = ("kind", "decision", "risk_level", "limit_stage", "arm_account_hold")
    search_fields = ("user__telegram_id", "reason", "id", "engine_version", "policy_version")
    date_hierarchy = "created_at"
    readonly_fields = [f.name for f in RiskAssessment._meta.fields]


RISK_EVENT_CATEGORIES: dict[str, tuple[str, tuple[str, ...]]] = {
    "restrictions": (
        _("Freezes / holds / blocks"),
        (
            RiskEvent.TYPE_ACCOUNT_HOLD_ARMED,
            RiskEvent.TYPE_ORDER_FROZEN,
            RiskEvent.TYPE_OP_FROZEN,
            RiskEvent.TYPE_USER_BLOCKED,
            RiskEvent.TYPE_MONEY_OPS_FROZEN,
            RiskEvent.TYPE_REWARD_BALANCE_FROZEN,
            RiskEvent.TYPE_NFT_INVENTORY_FROZEN,
            RiskEvent.TYPE_LIMIT_PENALTY,
        ),
    ),
    "releases": (
        _("Releases / clears"),
        (
            RiskEvent.TYPE_ACCOUNT_HOLD_CLEARED,
            RiskEvent.TYPE_RISK_RESET,
            RiskEvent.TYPE_REHAB_CLEARED,
            RiskEvent.TYPE_ORDER_UNFROZEN,
            RiskEvent.TYPE_ORDER_APPROVED,
            RiskEvent.TYPE_OP_UNFROZEN,
            RiskEvent.TYPE_OP_APPROVED,
            RiskEvent.TYPE_USER_UNBLOCKED,
            RiskEvent.TYPE_MONEY_OPS_UNFROZEN,
            RiskEvent.TYPE_REWARD_BALANCE_UNFROZEN,
            RiskEvent.TYPE_NFT_INVENTORY_UNFROZEN,
        ),
    ),
    "decisions": (
        _("Engine decisions"),
        (RiskEvent.TYPE_DECISION_HOLD, RiskEvent.TYPE_DECISION_REJECT),
    ),
    "attempts": (
        _("Blocked attempts"),
        (RiskEvent.TYPE_ATTEMPT_BLOCKED,),
    ),
}

_RISK_EVENT_COLORS: dict[str, str] = {
    **{t: "#DC2626" for t in RISK_EVENT_CATEGORIES["restrictions"][1]},
    **{t: "#16A34A" for t in RISK_EVENT_CATEGORIES["releases"][1]},
    **{t: "#D97706" for t in RISK_EVENT_CATEGORIES["decisions"][1]},
    RiskEvent.TYPE_ATTEMPT_BLOCKED: "#7C3AED",
}


class RiskEventCategoryFilter(admin.SimpleListFilter):
    title = _("Category")
    parameter_name = "category"

    def lookups(self, request, model_admin):
        return [(key, label) for key, (label, _types) in RISK_EVENT_CATEGORIES.items()]

    def queryset(self, request, queryset):
        entry = RISK_EVENT_CATEGORIES.get(self.value() or "")
        if entry is None:
            return queryset
        return queryset.filter(event_type__in=entry[1])


class BlockedAttemptOperationFilter(admin.SimpleListFilter):
    title = _("Blocked operation")
    parameter_name = "operation"

    def lookups(self, request, model_admin):
        from .risk.events import _OPERATION_PATTERNS

        labels = [label for _p, label in _OPERATION_PATTERNS] + ["other"]
        return [(label, label) for label in dict.fromkeys(labels)]

    def queryset(self, request, queryset):
        value = self.value()
        if not value:
            return queryset
        return queryset.filter(event_type=RiskEvent.TYPE_ATTEMPT_BLOCKED, metadata__operation=value)


@admin.register(RiskEvent, site=admin_site)
class RiskEventAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "created_at",
        "event_badge",
        "user_link",
        "source",
        "code",
        "reason_short",
        "subject_link",
        "attempts_count",
        "risk_score",
        "risk_level",
        "actor",
    )
    list_display_links = ("created_at",)
    list_filter = (
        RiskEventCategoryFilter,
        BlockedAttemptOperationFilter,
        "event_type",
        "code",
        "source",
        "risk_level",
    )
    list_select_related = ("user", "actor", "order", "crypto_operation")
    search_fields = (
        "user__telegram_id",
        "user__username",
        "user__telegram_username",
        "code",
        "reason",
    )
    date_hierarchy = "created_at"
    list_per_page = 50
    fields = (
        "created_at",
        "event_type",
        "user",
        "source",
        "actor",
        "code",
        "reason",
        "risk_score",
        "risk_level",
        "order",
        "crypto_operation",
        "assessment",
        "assessment_factors_html",
        "metadata",
    )
    readonly_fields = [f.name for f in RiskEvent._meta.fields] + ["assessment_factors_html"]

    @admin.display(description=_("Event"), ordering="event_type")
    def event_badge(self, obj: RiskEvent):
        return status_badge(
            obj.event_type,
            label=obj.get_event_type_display(),
            colors=_RISK_EVENT_COLORS,
        )

    @admin.display(description=_("User"), ordering="user__telegram_id")
    def user_link(self, obj: RiskEvent):
        user = obj.user
        return format_html(
            "<a href='{}'>{}</a>",
            reverse("admin:core_user_change", args=[obj.user_id]),
            user.telegram_username or user.username or user.telegram_id or obj.user_id,
        )

    @admin.display(description=_("Reason"))
    def reason_short(self, obj: RiskEvent):
        text = obj.reason or "—"
        return text if len(text) <= 70 else f"{text[:70]}…"

    @admin.display(description=_("Attempts"))
    def attempts_count(self, obj: RiskEvent):
        if obj.event_type != RiskEvent.TYPE_ATTEMPT_BLOCKED:
            return "—"
        return (obj.metadata or {}).get("attempts") or 1

    @admin.display(description=_("Subject"))
    def subject_link(self, obj: RiskEvent):
        if obj.event_type == RiskEvent.TYPE_ATTEMPT_BLOCKED:
            return (obj.metadata or {}).get("operation") or "—"
        if obj.order_id:
            return format_html(
                "<a href='{}'>{} #{}</a>",
                reverse("admin:core_buyorder_change", args=[obj.order_id]),
                _("Order"),
                getattr(obj.order, "number", None) or str(obj.order_id)[:8],
            )
        if obj.crypto_operation_id:
            return format_html(
                "<a href='{}'>{} #{}</a>",
                reverse("admin:core_cryptooperation_change", args=[obj.crypto_operation_id]),
                _("Operation"),
                getattr(obj.crypto_operation, "number", None) or str(obj.crypto_operation_id)[:8],
            )
        return "—"

    @admin.display(description=_("Score breakdown at decision"))
    def assessment_factors_html(self, obj: RiskEvent | None = None):
        if obj is None or not obj.assessment_id:
            return "—"
        factors = obj.assessment.factors or []
        rows = [
            (
                f.get("module") or "—",
                f.get("score") or 0,
                f.get("level") or "—",
                "; ".join(str(r) for r in (f.get("reasons") or [])[:4]) or "—",
            )
            for f in factors
            if isinstance(f, dict)
        ]
        if not rows:
            return "—"
        return format_html_join(
            "",
            "<div><code>{}</code> · {} · {} · {}</div>",
            rows,
        )


class TrimmedPercentField(forms.DecimalField):
    """Percent input without trailing ``.00`` (keeps ``.5`` / ``.25``)."""

    def prepare_value(self, value):
        if value in (None, ""):
            return value
        if isinstance(value, str):
            return value
        try:
            amount = Decimal(str(value))
        except Exception:  # noqa: BLE001
            return value
        if amount == amount.to_integral_value():
            return str(int(amount))
        return format(amount, "f").rstrip("0").rstrip(".")

    def to_python(self, value):
        if isinstance(value, str):
            value = value.replace(" ", "").replace(",", ".")
        return super().to_python(value)


class SubscriptionPlanForm(forms.ModelForm):
    discount_percent = TrimmedPercentField(
        label=_("Discount (%)"),
        min_value=Decimal("0"),
        max_value=Decimal("50"),
        decimal_places=2,
        max_digits=5,
        widget=UnfoldAdminTextInputWidget(attrs={"autocomplete": "off", "inputmode": "decimal"}),
    )
    price_uzs = SpacedUzsDecimalField(
        label=_("Cost (UZS)"),
        min_value=Decimal("0.01"),
        decimal_places=2,
        max_digits=18,
        widget=UnfoldAdminTextInputWidget(
            attrs={
                "autocomplete": "off",
                "inputmode": "decimal",
                "data-starpay-uzs-format": "1",
            }
        ),
    )

    class Meta:
        model = SubscriptionPlan
        fields = (
            "code",
            "title",
            "discount_percent",
            "price_uzs",
            "is_enabled",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "title" in self.fields:
            self.fields["title"].label = _("Name")
            self.fields["title"].help_text = ""
        if "discount_percent" in self.fields:
            self.fields["discount_percent"].help_text = ""
        if "price_uzs" in self.fields:
            self.fields["price_uzs"].help_text = ""
        if "is_enabled" in self.fields:
            self.fields["is_enabled"].label = _("Active_f")
            self.fields["is_enabled"].help_text = ""
        if "code" in self.fields:
            self.fields["code"].help_text = ""

    def clean_discount_percent(self):
        pct = self.cleaned_data.get("discount_percent")
        if pct is None:
            raise ValidationError(_("Enter a valid discount percent."))
        if pct < 0 or pct > Decimal("50"):
            raise ValidationError(_("Discount must be between 0 and 50."))
        return pct.quantize(Decimal("0.01"))

    def clean_price_uzs(self):
        price = self.cleaned_data.get("price_uzs")
        if price is None:
            raise ValidationError(_("Enter a valid UZS price."))
        if price <= 0:
            raise ValidationError(_("Price must be greater than zero."))
        return price.quantize(Decimal("0.01"))


@admin.register(SubscriptionPlan, site=admin_site)
class SubscriptionPlanAdmin(UnfoldModelAdmin):
    form = SubscriptionPlanForm
    list_display = (
        "name_display",
        "discount_display",
        "cost_display",
        "active_display",
    )
    list_display_links = ("name_display",)
    list_filter = ("is_enabled",)
    search_fields = ("code", "title")
    ordering = ("sort_order", "id")

    class Media:
        js = ("core/js/admin_uzs_amount.js",)

    def get_fields(self, request, obj=None):
        fields = ["title", "discount_percent", "price_uzs", "is_enabled"]
        if obj is None:
            return ["code", *fields]
        return fields

    def get_fieldsets(self, request, obj=None):
        return [(None, {"fields": self.get_fields(request, obj)})]

    @admin.display(description=_("Name"), ordering="title")
    def name_display(self, obj: SubscriptionPlan | None = None):
        if obj is None:
            return "—"
        return (obj.title or "").strip() or (obj.code or "").strip() or "—"

    @admin.display(description=_("Discount"), ordering="discount_percent")
    def discount_display(self, obj: SubscriptionPlan | None = None):
        if obj is None:
            return "—"
        return _format_discount_percent(obj.discount_percent)

    @admin.display(description=_("Cost"), ordering="price_uzs")
    def cost_display(self, obj: SubscriptionPlan | None = None):
        if obj is None:
            return "—"
        return f"{format_uzs_spaced(obj.price_uzs)} {_('sum')}"

    @admin.display(description=_("Active_f"), boolean=True, ordering="is_enabled")
    def active_display(self, obj: SubscriptionPlan | None = None):
        return bool(obj.is_enabled) if obj is not None else False


@admin.register(SubscriptionOrder, site=admin_site)
class SubscriptionOrderAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "number",
        "user",
        "plan",
        "discount_percent",
        "duration_days",
        "status",
        "amount_fiat",
        "paid_at",
        "created_at",
    )
    list_filter = ("status",)
    search_fields = ("id", "number", "user__telegram_id", "idempotency_key")
    actions_detail = ["activate_held_subscription"]

    @action(description=_("Activate held subscription"))
    def activate_held_subscription(self, request, object_id):
        from .subscriptions import admin_activate_held_subscription_order

        try:
            result = admin_activate_held_subscription_order(order_id=str(object_id))
            if result.get("already_active"):
                messages.info(request, _("Subscription already active."))
            else:
                messages.success(request, _("Held subscription activated."))
        except ClientError as exc:
            messages.error(request, exc.client_message or str(exc.code))
        except Exception as exc:  # noqa: BLE001
            logger.exception("admin_activate_held_subscription failed order=%s", object_id)
            messages.error(request, _("Activate failed: %(error)s") % {"error": exc})
        return HttpResponseRedirect("../")


@admin.register(UserSubscription, site=admin_site)
class UserSubscriptionAdmin(UnfoldModelAdmin):
    list_display = (
        "user",
        "plan_title",
        "discount_percent",
        "price_uzs",
        "status",
        "starts_at",
        "ends_at",
        "created_at",
    )
    list_editable = ("status",)
    list_filter = ("status",)
    search_fields = ("user__telegram_id", "plan__code", "plan_code", "plan_title")
    autocomplete_fields = ("user", "plan")
    fields = (
        "user",
        "plan",
        "subscription_order",
        "plan_code",
        "plan_title",
        "discount_percent",
        "price_uzs",
        "duration_days",
        "status",
        "starts_at",
        "ends_at",
        "created_at",
        "updated_at",
    )
    readonly_fields = (
        "plan_code",
        "plan_title",
        "discount_percent",
        "price_uzs",
        "duration_days",
        "created_at",
        "updated_at",
    )


class TaskDefinitionForm(forms.ModelForm):
    reward_asset = forms.ChoiceField(
        label=_("Asset"),
        choices=(("STARS", _("Stars")),),
        initial="STARS",
        widget=UnfoldAdminSelectWidget,
    )
    reward_amount = SpacedIntegerField(
        label=_("Quantity"),
        min_value=0,
        widget=UnfoldAdminTextInputWidget(
            attrs={
                "autocomplete": "off",
                "inputmode": "numeric",
                "data-starpay-uzs-format": "1",
            }
        ),
    )

    class Meta:
        model = TaskDefinition
        fields = (
        "code",
        "title",
        "cadence",
        "metric",
        "target_count",
        "reward_asset",
            "reward_amount",
        "is_enabled",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "cadence" in self.fields:
            self.fields["cadence"].label = _("Cadence")
            self.fields["cadence"].help_text = ""
        if "metric" in self.fields:
            self.fields["metric"].label = _("Metric")
            self.fields["metric"].help_text = ""
        if "target_count" in self.fields:
            self.fields["target_count"].label = _("Quantity")
            self.fields["target_count"].help_text = ""
            self.fields["target_count"].required = False
        if "is_enabled" in self.fields:
            self.fields["is_enabled"].label = _("Active_f")
            self.fields["is_enabled"].help_text = ""
        if "reward_asset" in self.fields:
            self.fields["reward_asset"].help_text = ""
            self.fields["reward_asset"].initial = "STARS"
        if "reward_amount" in self.fields:
            self.fields["reward_amount"].help_text = ""
        instance = getattr(self, "instance", None)
        if instance is not None and instance.pk and not self.is_bound:
            raw = getattr(instance, "reward_amount", None)
            try:
                self.initial["reward_amount"] = format_uzs_spaced(int(Decimal(raw or 0)))
            except (TypeError, ValueError, OverflowError, ArithmeticError):
                self.initial["reward_amount"] = format_uzs_spaced(0)
            self.initial["reward_asset"] = "STARS"

    def clean_reward_asset(self):
        return "STARS"

    def clean_reward_amount(self):
        value = self.cleaned_data.get("reward_amount")
        if value is None:
            raise ValidationError(_("Enter a valid integer."))
        return Decimal(int(value))

    def clean(self):
        cleaned = super().clean()
        metric = cleaned.get("metric")
        count_metrics = {
            TaskDefinition.METRIC_INVITE_COUNT,
            TaskDefinition.METRIC_BUY_COUNT,
        }
        if metric in count_metrics:
            target = cleaned.get("target_count")
            if target is None or int(target) < 1:
                self.add_error("target_count", _("Enter a valid integer."))
        else:
            cleaned["target_count"] = 1
        return cleaned


@admin.register(TaskDefinition, site=admin_site)
class TaskDefinitionAdmin(UnfoldModelAdmin):
    form = TaskDefinitionForm
    list_display = (
        "task_summary_display",
        "cadence_display",
        "reward_display",
        "active_display",
    )
    list_filter = ("cadence", "metric", "is_enabled")
    search_fields = ("code", "title")
    ordering = ("sort_order", "id")

    class Media:
        js = (
            "core/js/admin_uzs_amount.js",
            "core/js/admin_task_form.js",
        )

    def get_fieldsets(self, request, obj=None):
        main = ["metric", "target_count", "cadence", "is_enabled"]
        if obj is None:
            main = ["code", "title", *main]
        return [
            (None, {"fields": main}),
            (_("Reward"), {"fields": ("reward_asset", "reward_amount")}),
        ]

    @admin.display(description=_("Tasks"), ordering="metric")
    def task_summary_display(self, obj: TaskDefinition | None = None):
        if obj is None:
            return "—"
        count = int(obj.target_count or 0)
        spaced = format_uzs_spaced(count) or "0"
        if obj.metric == TaskDefinition.METRIC_INVITE_COUNT:
            return _("%(count)s invites") % {"count": spaced}
        if obj.metric == TaskDefinition.METRIC_BUY_COUNT:
            return _("%(count)s purchases") % {"count": spaced}
        if obj.metric == TaskDefinition.METRIC_BOT_OPEN:
            return str(_("Bot open"))
        if obj.metric == TaskDefinition.METRIC_CHANNEL_JOIN:
            return str(_("Channel join"))
        return obj.get_metric_display()

    @admin.display(description=_("Cadence"), ordering="cadence")
    def cadence_display(self, obj: TaskDefinition | None = None):
        if obj is None:
            return "—"
        return obj.get_cadence_display()

    @admin.display(description=_("Reward"), ordering="reward_amount")
    def reward_display(self, obj: TaskDefinition | None = None):
        if obj is None:
            return "—"
        from .admin_stars import stars_amount_html

        return stars_amount_html(obj.reward_amount)

    @admin.display(description=_("Active_f"), boolean=True, ordering="is_enabled")
    def active_display(self, obj: TaskDefinition | None = None):
        return bool(obj.is_enabled) if obj is not None else False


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
