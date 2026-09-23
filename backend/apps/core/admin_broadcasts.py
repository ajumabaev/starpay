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

from .admin_badges import status_badge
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
        help_text=_(
            "Optional overrides. Leave empty to use bot defaults "
            "(📱 Open StarPay / Открыть StarPay / StarPay ni ochish)."
        ),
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
        # New inline rows default to active Open StarPay.
        if not getattr(inst, "pk", None):
            self.fields["is_active"].initial = True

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
    # No phantom empty row — an unsaved "Open StarPay" line looked configured but never sent.
    extra = 0
    min_num = 0
    ordering = ("position", "id")
    ordering_field = "position"
    hide_ordering_field = True
    fields = ("preset", "labels", "is_active")
    verbose_name = _("Button")
    verbose_name_plural = _(
        "Buttons (add Open StarPay here — without a saved row the message has no keyboard)"
    )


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

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        msg = form.instance
        if msg.buttons.count() == 0:
            if not change:
                BroadcastMessageButton.objects.create(
                    message=msg,
                    preset=BroadcastMessageButton.PRESET_OPEN_STARPAY,
                    position=0,
                    is_active=True,
                )
                messages.info(request, _("Added default Open StarPay button."))
            else:
                messages.warning(
                    request,
                    _(
                        "No buttons saved on this message — Telegram will get text/sticker "
                        "without a keyboard. Click «Add another Button», then Save."
                    ),
                )
        elif msg.buttons.filter(is_active=True).count() < 1:
            messages.warning(
                request,
                _("All buttons are inactive — message will send without a keyboard."),
            )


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
class BroadcastRunAdmin(UnfoldModelAdmin):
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
    search_fields = ("campaign__name", "id")
    list_select_related = ("campaign",)
    ordering = ("-id",)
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
    actions = ["retry_failed_action"]
    actions_detail = ["retry_failed_detail"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description=_("Status"))
    def status_display(self, obj: BroadcastRun):
        return status_badge(obj.status)

    @admin.action(description=_("Retry failed deliveries"))
    def retry_failed_action(self, request, queryset):
        from .broadcasts import retry_failed_in_run

        queued = 0
        for run in queryset:
            result = retry_failed_in_run(run.pk)
            if result.get("ok"):
                queued += int(result.get("queued") or 0)
        if queued:
            messages.success(request, _("Queued %(n)s failed deliveries for retry.") % {"n": queued})
        else:
            messages.warning(request, _("No failed deliveries to retry."))

    @action(description=_("Retry failed"))
    def retry_failed_detail(self, request, object_id):
        from .broadcasts import retry_failed_in_run

        result = retry_failed_in_run(int(object_id))
        if result.get("ok"):
            messages.success(
                request,
                _("Queued %(n)s failed deliveries for retry.") % {"n": result.get("queued")},
            )
        else:
            messages.warning(
                request,
                _("Could not retry: %(reason)s") % {"reason": result.get("reason") or result},
            )
        return HttpResponseRedirect(reverse("admin:core_broadcastrun_change", args=[object_id]))


@admin.register(BroadcastDelivery, site=admin_site)
class BroadcastDeliveryAdmin(UnfoldModelAdmin):
    list_display = (
        "id",
        "run",
        "campaign",
        "user",
        "message",
        "status_display",
        "error_code",
        "error_detail_short",
        "sent_at",
        "created_at",
    )
    list_filter = ("status", "campaign", "error_code", "message")
    search_fields = (
        "id",
        "user__telegram_id",
        "user__telegram_username",
        "user__username",
        "message__name",
        "error_code",
        "error_detail",
    )
    list_select_related = ("run", "campaign", "user", "message")
    ordering = ("-id",)
    readonly_fields = (
        "run",
        "campaign",
        "user",
        "message",
        "status",
        "error_code",
        "error_detail",
        "sent_at",
        "created_at",
    )
    actions = ["retry_selected"]
    actions_detail = ["retry_one"]
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description=_("Status"))
    def status_display(self, obj: BroadcastDelivery):
        return status_badge(obj.status)

    @admin.display(description=_("Error"))
    def error_detail_short(self, obj: BroadcastDelivery) -> str:
        detail = (obj.error_detail or "").strip()
        return detail[:80] + ("…" if len(detail) > 80 else "")

    @admin.action(description=_("Retry send (once)"))
    def retry_selected(self, request, queryset):
        from .broadcasts import enqueue_retry_deliveries

        ids = list(queryset.values_list("id", flat=True)[:2000])
        result = enqueue_retry_deliveries(ids)
        if result.get("ok"):
            messages.success(
                request,
                _("Queued %(n)s deliveries for one-shot retry.") % {"n": result.get("queued")},
            )
        else:
            messages.warning(request, _("Nothing queued."))

    @action(description=_("Retry send"))
    def retry_one(self, request, object_id):
        from .broadcasts import enqueue_retry_deliveries

        result = enqueue_retry_deliveries([int(object_id)])
        if result.get("ok"):
            messages.success(request, _("Retry queued (single attempt)."))
        else:
            messages.warning(request, _("Could not queue retry."))
        return HttpResponseRedirect(reverse("admin:core_broadcastdelivery_change", args=[object_id]))
