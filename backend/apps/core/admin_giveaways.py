"""Admin for ticket giveaways."""

from __future__ import annotations

from django import forms
from django.contrib import admin, messages
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin as UnfoldModelAdmin, TabularInline
from unfold.decorators import action

from .admin_badges import BrowseOnlyMixin
from .admin_site import admin_site
from .models import (
    Giveaway,
    GiveawayEntry,
    GiveawayParticipation,
    GiveawayPrize,
    GiveawayWinner,
    TelegramGift,
)


def _giveaway_locked(obj: Giveaway | None) -> bool:
    if obj is None:
        return False
    return obj.drawn_at is not None or obj.status == Giveaway.STATUS_CANCELLED


class GiveawayPrizeInline(TabularInline):
    model = GiveawayPrize
    extra = 1
    fields = ("sort_order", "telegram_gift")
    autocomplete_fields = ("telegram_gift",)
    ordering = ("sort_order",)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "telegram_gift":
            available = Q(is_available=True)
            giveaway_id = ""
            match = getattr(request, "resolver_match", None)
            if match is not None:
                giveaway_id = str((match.kwargs or {}).get("object_id") or "")
            if giveaway_id:
                kept = GiveawayPrize.objects.filter(giveaway_id=giveaway_id).values(
                    "telegram_gift_id"
                )
                qs = TelegramGift.objects.filter(available | Q(pk__in=kept))
            else:
                qs = TelegramGift.objects.filter(available)
            kwargs["queryset"] = qs.order_by("sort_order", "star_count")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def has_add_permission(self, request, obj=None):
        if _giveaway_locked(obj):
            return False
        return super().has_add_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        if _giveaway_locked(obj):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if _giveaway_locked(obj):
            return False
        return super().has_delete_permission(request, obj)


class GiveawayAdminForm(forms.ModelForm):
    class Meta:
        model = Giveaway
        fields = (
            "ends_at",
            "status",
            "min_tickets_per_entry",
        )

    def clean(self):
        cleaned = super().clean()
        instance = self.instance
        ends_at = cleaned.get("ends_at")
        status = cleaned.get("status")
        if instance.pk and _giveaway_locked(instance):
            return cleaned
        if status == Giveaway.STATUS_CANCELLED:
            self.add_error(
                "status",
                _("Use Cancel giveaway to cancel and refund tickets."),
            )
        if instance.pk and instance.entries.exists() and ends_at:
            if ends_at <= timezone.now():
                self.add_error("ends_at", _("Cannot set end time in the past after entries exist."))
        return cleaned


@admin.register(Giveaway, site=admin_site)
class GiveawayAdmin(UnfoldModelAdmin):
    form = GiveawayAdminForm
    inlines = (GiveawayPrizeInline,)
    list_display = (
        "status",
        "ends_at",
        "prize_count_display",
        "ticket_pool_total",
        "participant_count",
        "drawn_at",
    )
    list_filter = ("status",)
    search_fields = ("id",)
    readonly_fields = (
        "ticket_pool_total",
        "participant_count",
        "completed_at",
        "drawn_at",
        "created_at",
        "updated_at",
    )
    actions = ("run_draw_action",)
    actions_detail = ["cancel_giveaway_action"]

    @admin.display(description=_("Prizes"))
    def prize_count_display(self, obj: Giveaway | None = None):
        if not obj:
            return "—"
        return obj.prizes.count()

    def get_readonly_fields(self, request, obj=None):
        ro = list(self.readonly_fields)
        if obj and _giveaway_locked(obj):
            ro.extend(["ends_at", "status", "min_tickets_per_entry"])
        elif obj and obj.status != Giveaway.STATUS_DRAFT:
            ro.append("status")
        return ro

    def get_actions_detail(self, request, object_id):
        actions = list(super().get_actions_detail(request, object_id))
        obj = self.get_object(request, object_id)
        if not obj:
            return []
        if obj.drawn_at is not None:
            return []
        if obj.status != Giveaway.STATUS_ACTIVE:
            return []
        return actions

    def _redirect_change(self, object_id):
        opts = self.model._meta
        return HttpResponseRedirect(
            reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[object_id])
        )

    @action(description=_("Cancel giveaway / Отменить розыгрыш"))
    def cancel_giveaway_action(self, request, object_id):
        from .giveaways import cancel_giveaway

        result = cancel_giveaway(str(object_id))
        reason = result.get("reason")
        if reason == "already_drawn":
            messages.error(request, _("Giveaway already drawn; cannot cancel."))
        elif result.get("skipped") and reason == "already_cancelled":
            messages.info(request, _("Giveaway already cancelled."))
        elif result.get("ok"):
            messages.success(request, _("Giveaway cancelled. Tickets refunded."))
        else:
            messages.error(
                request,
                _("Cancel failed (%(reason)s).") % {"reason": reason or "?"},
            )
        return self._redirect_change(object_id)

    def save_formset(self, request, form, formset, change):
        obj = form.instance
        if _giveaway_locked(obj):
            formset.save(commit=False)
            return
        if change and obj.pk and obj.entries.exists():
            if formset.has_changed():
                messages.error(
                    request,
                    _("Prizes cannot be changed after the first participant entry."),
                )
            formset.save(commit=False)
            return
        super().save_formset(request, form, formset, change)

    @admin.action(description=_("Run draw now (ended active giveaways only)"))
    def run_draw_action(self, request, queryset):
        from .giveaways import draw_giveaway

        done = 0
        for gw in queryset:
            if gw.status != Giveaway.STATUS_ACTIVE:
                messages.warning(request, _("%(label)s: not active") % {"label": gw})
                continue
            if gw.ends_at > timezone.now():
                messages.warning(request, _("%(label)s: not ended yet") % {"label": gw})
                continue
            result = draw_giveaway(str(gw.id), force=True)
            if result.get("ok"):
                done += 1
            else:
                messages.error(
                    request,
                    _("%(label)s: draw failed (%(reason)s)")
                    % {"label": gw, "reason": result.get("reason", "?")},
                )
        if done:
            messages.success(request, _("Drew %(n)s giveaway(s).") % {"n": done})


@admin.register(GiveawayParticipation, site=admin_site)
class GiveawayParticipationAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("giveaway", "user", "tickets_total", "first_entered_at", "last_entered_at")
    list_filter = ("giveaway",)
    search_fields = ("user__telegram_id", "user__username", "giveaway__id")
    date_hierarchy = "last_entered_at"


@admin.register(GiveawayEntry, site=admin_site)
class GiveawayEntryAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("giveaway", "user", "tickets", "created_at")
    list_filter = ("giveaway",)
    search_fields = ("user__telegram_id", "user__username", "giveaway__id")
    date_hierarchy = "created_at"


@admin.register(GiveawayWinner, site=admin_site)
class GiveawayWinnerAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("giveaway", "place", "user", "prize_title", "user_gift", "created_at")
    list_filter = ("giveaway",)
    list_select_related = ("giveaway_prize", "giveaway_prize__telegram_gift")
    search_fields = ("user__telegram_id", "user__username", "giveaway__id")
    date_hierarchy = "created_at"

    @admin.display(description=_("Prize"))
    def prize_title(self, obj: GiveawayWinner | None = None):
        if not obj or not obj.giveaway_prize_id:
            return "—"
        prize = obj.giveaway_prize
        frozen = (prize.snapshot_title_en or "").strip()
        if prize.snapshot_taken_at and frozen:
            return frozen
        gift = prize.telegram_gift
        return gift.resolve_title("en") if gift else "—"
