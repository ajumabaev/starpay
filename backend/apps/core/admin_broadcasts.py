"""Django admin for Telegram broadcast campaigns."""

from __future__ import annotations

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin as UnfoldModelAdmin
from unfold.admin import TabularInline
from unfold.decorators import action

from .admin_badges import BrowseOnlyMixin, status_badge
from .admin_broadcast_widgets import LocaleTabsField
from .admin_labels import apply_admin_model_labels
from .admin_site import admin_site
from .models import (
    BroadcastCampaign,
    BroadcastCampaignMessage,
    BroadcastDelivery,
    BroadcastMessage,
    BroadcastMessageButton,
    BroadcastRun,
)

apply_admin_model_labels(
    (
        BroadcastMessage,
        BroadcastMessageButton,
        BroadcastCampaign,
        BroadcastCampaignMessage,
        BroadcastRun,
        BroadcastDelivery,
    )
)


class BroadcastMessageButtonAdminForm(forms.ModelForm):
    labels = LocaleTabsField(
        required=False,
        textarea=False,
        maxlength=64,
        label=_("Button labels"),
        help_text=_("Optional overrides per locale. Empty → bot defaults (Open StarPay)."),
    )

    class Meta:
        model = BroadcastMessageButton
        fields = ("preset", "is_active")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        inst = self.instance
        self.fields["labels"].initial = {
            "en": getattr(inst, "label_en", "") or "",
            "ru": getattr(inst, "label_ru", "") or "",
            "uz": getattr(inst, "label_uz", "") or "",
        }

    def save(self, commit=True):
        obj = super().save(commit=False)
        labels = self.cleaned_data.get("labels") or {}
        obj.label_en = (labels.get("en") or "")[:64]
        obj.label_ru = (labels.get("ru") or "")[:64]
        obj.label_uz = (labels.get("uz") or "")[:64]
        if commit:
            obj.save()
        return obj


class BroadcastMessageButtonInline(TabularInline):
    model = BroadcastMessageButton
    form = BroadcastMessageButtonAdminForm
    extra = 1
    ordering = ("position", "id")
    ordering_field = "position"
    hide_ordering_field = True
    fields = ("preset", "labels", "is_active")


class BroadcastCampaignMessageInline(TabularInline):
    model = BroadcastCampaignMessage
    extra = 1
    ordering = ("position", "id")
    ordering_field = "position"
    hide_ordering_field = True
    autocomplete_fields = ("message",)
    fields = ("message",)


class BroadcastCampaignAdminForm(forms.ModelForm):
    class Meta:
        model = BroadcastCampaign
        fields = "__all__"

    def clean(self):
        cleaned = super().clean()
        mode = cleaned.get("audience_mode")
        schedule = cleaned.get("schedule_mode")
        interval_value = cleaned.get("interval_value") or 0
        inactive_only = cleaned.get("inactive_only")
        inactive_value = cleaned.get("inactive_value") or 0

        if schedule == BroadcastCampaign.SCHEDULE_CYCLIC and interval_value < 1:
            raise ValidationError({"interval_value": _("Cyclic campaigns need interval ≥ 1.")})

        if inactive_only and inactive_value < 1:
            raise ValidationError({"inactive_value": _("Inactive threshold must be ≥ 1.")})

        self._audience_mode_for_m2m = mode
        return cleaned


class BroadcastMessageAdminForm(forms.ModelForm):
    body = LocaleTabsField(
        required=False,
        textarea=True,
        rows=8,
        label=_("Message text"),
        help_text=_("Localized body (EN required for text messages). Ignored for stickers."),
    )

    class Meta:
        model = BroadcastMessage
        fields = ("name", "is_active", "content_type", "parse_mode", "sticker_file_id")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        inst = self.instance
        self.fields["body"].initial = {
            "en": getattr(inst, "text_en", "") or "",
            "ru": getattr(inst, "text_ru", "") or "",
            "uz": getattr(inst, "text_uz", "") or "",
        }

    def clean(self):
        cleaned = super().clean()
        content_type = cleaned.get("content_type") or BroadcastMessage.CONTENT_TEXT
        body = cleaned.get("body") or {}
        sticker = (cleaned.get("sticker_file_id") or "").strip()
        if content_type == BroadcastMessage.CONTENT_STICKER:
            if not sticker:
                raise ValidationError({"sticker_file_id": _("Sticker file_id is required.")})
            cleaned["sticker_file_id"] = sticker
            cleaned["body"] = {"en": "", "ru": "", "uz": ""}
        else:
            if not (body.get("en") or "").strip():
                raise ValidationError({"body": _("English message text is required.")})
            cleaned["sticker_file_id"] = ""
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)
        body = self.cleaned_data.get("body") or {}
        obj.text_en = (body.get("en") or "").strip()
        obj.text_ru = (body.get("ru") or "").strip()
        obj.text_uz = (body.get("uz") or "").strip()
        if commit:
            obj.save()
        return obj


@admin.register(BroadcastMessage, site=admin_site)
class BroadcastMessageAdmin(UnfoldModelAdmin):
    form = BroadcastMessageAdminForm
    list_display = ("id", "name", "content_type", "is_active", "parse_mode", "button_count", "updated_at")
    list_filter = ("is_active", "content_type", "parse_mode")
    search_fields = ("name", "text_en", "text_ru", "text_uz", "sticker_file_id")
    ordering = ("-updated_at",)
    inlines = (BroadcastMessageButtonInline,)
    fieldsets = (
        (None, {"fields": ("name", "is_active", "content_type")}),
        (
            _("Text"),
            {
                "fields": ("body", "parse_mode"),
                "description": _("Tabs: English / Русский / Oʻzbekcha. Used when content type is Text."),
            },
        ),
        (
            _("Sticker"),
            {
                "fields": ("sticker_file_id",),
                "description": _(
                    "Used when content type is Sticker. Paste Telegram sticker file_id; text is not sent."
                ),
            },
        ),
    )

    @admin.display(description=_("Buttons"))
    def button_count(self, obj: BroadcastMessage) -> int:
        return obj.buttons.filter(is_active=True).count()


@admin.register(BroadcastCampaign, site=admin_site)
class BroadcastCampaignAdmin(UnfoldModelAdmin):
    form = BroadcastCampaignAdminForm
    list_display = (
        "id",
        "name",
        "is_active",
        "audience_mode",
        "schedule_mode",
        "inactive_only",
        "next_run_at",
        "last_run_at",
        "once_completed_at",
    )
    list_filter = ("is_active", "audience_mode", "schedule_mode", "inactive_only")
    search_fields = ("name",)
    ordering = ("id",)
    filter_horizontal = ("audience_users",)
    inlines = (BroadcastCampaignMessageInline,)
    readonly_fields = ("last_run_at", "once_completed_at", "created_at", "updated_at")
    actions_detail = ["run_now"]
    fieldsets = (
        (
            None,
            {
                "fields": ("name", "is_active"),
                "description": _(
                    "Once campaigns auto-disable after a successful run. "
                    "Turn Active on again and Save to re-arm (clears Once completed)."
                ),
            },
        ),
        (
            _("Audience"),
            {
                "fields": (
                    "audience_mode",
                    "audience_users",
                    "inactive_only",
                    "inactive_unit",
                    "inactive_value",
                ),
            },
        ),
        (
            _("Schedule"),
            {
                "fields": (
                    "schedule_mode",
                    "interval_unit",
                    "interval_value",
                    "next_run_at",
                    "min_gap_seconds",
                ),
            },
        ),
        (
            _("Status"),
            {
                "fields": ("last_run_at", "once_completed_at", "created_at", "updated_at"),
            },
        ),
    )

    def save_model(self, request, obj: BroadcastCampaign, form, change):
        """Re-arm once campaigns when Active is on but a previous once run already finished."""
        rearmed = False
        if obj.is_active and obj.schedule_mode == BroadcastCampaign.SCHEDULE_ONCE and obj.once_completed_at:
            obj.once_completed_at = None
            if obj.next_run_at is None:
                obj.next_run_at = timezone.now()
            rearmed = True
        elif obj.is_active and obj.next_run_at is None:
            obj.next_run_at = timezone.now()
        super().save_model(request, obj, form, change)
        if rearmed:
            messages.info(
                request,
                _("Once campaign re-armed: Once completed cleared, next run scheduled now."),
            )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        campaign = form.instance
        mode = campaign.audience_mode
        n_users = campaign.audience_users.count()
        n_msgs = campaign.campaign_messages.count()
        errors: list[str] = []
        if mode == BroadcastCampaign.AUDIENCE_SINGLE and n_users != 1:
            errors.append(str(_("Single-user audience requires exactly one selected user.")))
        if mode == BroadcastCampaign.AUDIENCE_SELECTED and n_users < 1:
            errors.append(str(_("Selected audience requires at least one user.")))
        if n_msgs < 1:
            errors.append(str(_("Add at least one message to the campaign.")))
        for err in errors:
            messages.error(request, err)
        if (
            not errors
            and campaign.is_active
            and campaign.next_run_at is None
            and (
                campaign.schedule_mode != BroadcastCampaign.SCHEDULE_ONCE
                or campaign.once_completed_at is None
            )
        ):
            campaign.next_run_at = timezone.now()
            campaign.save(update_fields=["next_run_at", "updated_at"])

    @action(description=_("Run now"))
    def run_now(self, request, object_id):
        from .broadcasts import start_campaign_run

        campaign = BroadcastCampaign.objects.filter(pk=object_id).first()
        if campaign is None:
            messages.error(request, _("Campaign not found"))
            return HttpResponseRedirect(reverse("admin:core_broadcastcampaign_changelist"))
        if not campaign.is_active:
            messages.error(
                request,
                _("Campaign is disabled. Activate it before running."),
            )
            return HttpResponseRedirect(
                reverse("admin:core_broadcastcampaign_change", args=[object_id])
            )
        if campaign.campaign_messages.count() < 1:
            messages.error(request, _("Add at least one message before running."))
            return HttpResponseRedirect(
                reverse("admin:core_broadcastcampaign_change", args=[object_id])
            )
        # force=True only skips schedule due checks; is_active is still required.
        result = start_campaign_run(int(object_id), force=True)
        if result.get("ok"):
            messages.success(
                request,
                _("Run #%(run_id)s queued (%(targeted)s users).")
                % {
                    "run_id": result.get("run_id"),
                    "targeted": result.get("targeted"),
                },
            )
        else:
            messages.warning(
                request,
                _("Could not start run: %(reason)s")
                % {"reason": result.get("reason") or result},
            )
        return HttpResponseRedirect(
            reverse("admin:core_broadcastcampaign_change", args=[object_id])
        )


@admin.register(BroadcastRun, site=admin_site)
class BroadcastRunAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "id",
        "campaign",
        "status_display",
        "targeted_count",
        "sent_count",
        "failed_count",
        "skipped_count",
        "started_at",
        "finished_at",
    )
    list_filter = ("status", "campaign")
    search_fields = ("campaign__name",)
    list_select_related = ("campaign",)
    readonly_fields = (
        "campaign",
        "status",
        "started_at",
        "finished_at",
        "targeted_count",
        "sent_count",
        "failed_count",
        "skipped_count",
        "error_detail",
        "created_at",
    )

    @admin.display(description=_("Status"))
    def status_display(self, obj: BroadcastRun):
        return status_badge(obj.status)


@admin.register(BroadcastDelivery, site=admin_site)
class BroadcastDeliveryAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = (
        "id",
        "run",
        "campaign",
        "user",
        "message",
        "status_display",
        "error_code",
        "sent_at",
    )
    list_filter = ("status", "campaign", "error_code")
    search_fields = (
        "user__telegram_id",
        "user__telegram_username",
        "message__name",
        "error_code",
    )
    list_select_related = ("run", "campaign", "user", "message")

    @admin.display(description=_("Status"))
    def status_display(self, obj: BroadcastDelivery):
        return status_badge(obj.status)
