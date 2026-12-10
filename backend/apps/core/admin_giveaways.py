"""Admin for ticket giveaways."""

from __future__ import annotations

from django import forms
from django.contrib import admin, messages
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin as UnfoldModelAdmin, TabularInline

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


class GiveawayPrizeInline(TabularInline):
    model = GiveawayPrize
    extra = 1
    fields = ("sort_order", "telegram_gift")
    autocomplete_fields = ("telegram_gift",)
    ordering = ("sort_order",)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "telegram_gift":
            kwargs["queryset"] = TelegramGift.objects.filter(is_available=True).order_by(
                "sort_order", "star_count"
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class GiveawayAdminForm(forms.ModelForm):
    class Meta:
        model = Giveaway
        fields = (
            "title",
            "ends_at",
            "status",
            "min_tickets_per_entry",
        )

    def clean(self):
        cleaned = super().clean()
        instance = self.instance
        ends_at = cleaned.get("ends_at")
        if instance.pk and instance.drawn_at is not None:
            return cleaned
        if instance.pk and instance.entries.exists() and ends_at:
            if ends_at <= timezone.now():
                self.add_error("ends_at", _("Cannot set end time in the past after entries exist."))
        return cleaned


@admin.register(Giveaway, site=admin_site)
class GiveawayAdmin(UnfoldModelAdmin):
    form = GiveawayAdminForm
    inlines = (GiveawayPrizeInline,)
    list_display = (
        "title",
        "status",
        "ends_at",
        "prize_count_display",
        "ticket_pool_total",
        "participant_count",
        "drawn_at",
    )
    list_filter = ("status",)
    search_fields = ("title",)
    readonly_fields = (
        "ticket_pool_total",
        "participant_count",
        "completed_at",
        "drawn_at",
        "created_at",
        "updated_at",
    )
    actions = ("run_draw_action",)

    @admin.display(description=_("Prizes"))
    def prize_count_display(self, obj: Giveaway | None = None):
        if not obj:
            return "—"
        return obj.prizes.count()

    def get_readonly_fields(self, request, obj=None):
        ro = list(self.readonly_fields)
        if obj and obj.drawn_at is not None:
            ro.extend(["title", "ends_at", "status", "min_tickets_per_entry"])
        return ro

    def save_formset(self, request, form, formset, change):
        obj = form.instance
        if obj.drawn_at is not None:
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
                messages.warning(request, _("%(title)s: not active") % {"title": gw.title})
                continue
            if gw.ends_at > timezone.now():
                messages.warning(request, _("%(title)s: not ended yet") % {"title": gw.title})
                continue
            result = draw_giveaway(str(gw.id), force=True)
            if result.get("ok"):
                done += 1
            else:
                messages.error(
                    request,
                    _("%(title)s: draw failed (%(reason)s)")
                    % {"title": gw.title, "reason": result.get("reason", "?")},
                )
        if done:
            messages.success(request, _("Drew %(n)s giveaway(s).") % {"n": done})


@admin.register(GiveawayParticipation, site=admin_site)
class GiveawayParticipationAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("giveaway", "user", "tickets_total", "first_entered_at", "last_entered_at")
    list_filter = ("giveaway",)
    search_fields = ("user__telegram_id", "user__username", "giveaway__title")
    date_hierarchy = "last_entered_at"


@admin.register(GiveawayEntry, site=admin_site)
class GiveawayEntryAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("giveaway", "user", "tickets", "created_at")
    list_filter = ("giveaway",)
    search_fields = ("user__telegram_id", "user__username", "giveaway__title")
    date_hierarchy = "created_at"


@admin.register(GiveawayWinner, site=admin_site)
class GiveawayWinnerAdmin(BrowseOnlyMixin, UnfoldModelAdmin):
    list_display = ("giveaway", "place", "user", "prize_title", "user_gift", "created_at")
    list_filter = ("giveaway",)
    search_fields = ("user__telegram_id", "user__username", "giveaway__title")
    date_hierarchy = "created_at"

    @admin.display(description=_("Prize"))
    def prize_title(self, obj: GiveawayWinner | None = None):
        if not obj or not obj.giveaway_prize_id:
            return "—"
        gift = obj.giveaway_prize.telegram_gift
        return gift.resolve_title("en") if gift else "—"