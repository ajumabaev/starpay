"""Registry of fixed system Telegram messages (synced into BroadcastMessage rows)."""

from __future__ import annotations

from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _

from .order_system_broadcasts import (
    SYSTEM_AUTO_CANCEL,
    SYSTEM_ORDER_COMPLETED,
    SYSTEM_UNPAID_REMINDER,
)
from .prize_leaderboard_notifications import (
    CHANNEL_NEW_WEEK_STARTED,
    CHANNEL_RESULTS_SAMPLE,
    COUNTDOWN_TEXTS,
    DAILY_BELOW_TOP3,
    DAILY_DROP,
    DAILY_PLACE_TEXTS,
    DAILY_RISE,
    DAILY_SLIP,
    RESULTS_CONGRATS,
    RESULTS_DM,
)


@dataclass(frozen=True)
class SystemBroadcastSpec:
    system_key: str
    name: str
    system_group: str
    texts: dict[str, str]
    webapp_page_key: str = "home"
    schedule_notes: str = ""


def _group_schedule_notes() -> dict[str, str]:
    from .order_system_broadcasts import system_broadcast_timing_help_text
    from .prize_leaderboard_notifications import prize_broadcast_timing_help_text

    return {
        "order_system": str(system_broadcast_timing_help_text(ttl_minutes=30)),
        "prize_rating": str(prize_broadcast_timing_help_text()),
    }


def system_broadcast_specs() -> list[SystemBroadcastSpec]:
    group_notes = _group_schedule_notes()
    order_sched = group_notes["order_system"]
    prize_sched = group_notes["prize_rating"]
    specs: list[SystemBroadcastSpec] = []

    specs.append(
        SystemBroadcastSpec(
            system_key=SYSTEM_UNPAID_REMINDER.slug,
            name=str(_("Unpaid order reminder")),
            system_group="order_system",
            texts=dict(SYSTEM_UNPAID_REMINDER.texts),
            webapp_page_key="orders",
            schedule_notes=order_sched,
        )
    )
    specs.append(
        SystemBroadcastSpec(
            system_key=SYSTEM_AUTO_CANCEL.slug,
            name=str(_("Auto-cancel notice")),
            system_group="order_system",
            texts=dict(SYSTEM_AUTO_CANCEL.texts),
            webapp_page_key="stars",
            schedule_notes=order_sched,
        )
    )
    specs.append(
        SystemBroadcastSpec(
            system_key=SYSTEM_ORDER_COMPLETED.slug,
            name=str(_("Order completed")),
            system_group="order_system",
            texts=dict(SYSTEM_ORDER_COMPLETED.texts),
            webapp_page_key="orders",
            schedule_notes=order_sched,
        )
    )

    daily_meta = (
        ("prize_daily_place_1", _("Daily rank — 1st place"), DAILY_PLACE_TEXTS[1]),
        ("prize_daily_place_2", _("Daily rank — 2nd place"), DAILY_PLACE_TEXTS[2]),
        ("prize_daily_place_3", _("Daily rank — 3rd place"), DAILY_PLACE_TEXTS[3]),
        ("prize_daily_below_top3", _("Daily rank — below top 3"), DAILY_BELOW_TOP3),
        ("prize_daily_rise", _("Daily rank — rank rose"), DAILY_RISE),
        ("prize_daily_slip", _("Daily rank — rank slipped"), DAILY_SLIP),
        ("prize_daily_drop", _("Daily rank — dropped from top 3"), DAILY_DROP),
    )
    for key, title, texts in daily_meta:
        specs.append(
            SystemBroadcastSpec(
                system_key=key,
                name=str(title),
                system_group="prize_rating",
                texts=dict(texts),
                webapp_page_key="rating",
                schedule_notes=prize_sched,
            )
        )

    countdown_titles = {
        "countdown_24h": _("Countdown — 24 hours left"),
        "countdown_12h": _("Countdown — 12 hours left"),
        "countdown_5h": _("Countdown — 5 hours left"),
        "countdown_2h": _("Countdown — 2 hours left"),
        "countdown_1h": _("Countdown — 1 hour left"),
        "countdown_30m": _("Countdown — 30 minutes left"),
    }
    for key, title in countdown_titles.items():
        specs.append(
            SystemBroadcastSpec(
                system_key=f"prize_{key}",
                name=str(title),
                system_group="prize_rating",
                texts=dict(COUNTDOWN_TEXTS[key]),
                webapp_page_key="rating",
                schedule_notes=prize_sched,
            )
        )

    specs.append(
        SystemBroadcastSpec(
            system_key="prize_results_dm",
            name=str(_("Week results — DM (channel link)")),
            system_group="prize_rating",
            texts=dict(RESULTS_DM),
            webapp_page_key="rating",
            schedule_notes=prize_sched,
        )
    )
    specs.append(
        SystemBroadcastSpec(
            system_key="prize_channel_results_sample",
            name=str(_("Channel post — results (sample)")),
            system_group="prize_rating",
            texts={"ru": CHANNEL_RESULTS_SAMPLE, "en": CHANNEL_RESULTS_SAMPLE, "uz": CHANNEL_RESULTS_SAMPLE},
            webapp_page_key="rating",
            schedule_notes=prize_sched,
        )
    )
    specs.append(
        SystemBroadcastSpec(
            system_key="prize_channel_new_week",
            name=str(_("Channel post — new week started")),
            system_group="prize_rating",
            texts={
                "ru": CHANNEL_NEW_WEEK_STARTED,
                "en": CHANNEL_NEW_WEEK_STARTED,
                "uz": CHANNEL_NEW_WEEK_STARTED,
            },
            webapp_page_key="rating",
            schedule_notes=prize_sched,
        )
    )

    congrats_titles = {
        "1": _("Week end DM — 1st place"),
        "2": _("Week end DM — 2nd place"),
        "3": _("Week end DM — 3rd place"),
        "others": _("Week end DM — other participants"),
    }
    for place_key, title in congrats_titles.items():
        specs.append(
            SystemBroadcastSpec(
                system_key=f"prize_congrats_{place_key}",
                name=str(title),
                system_group="prize_rating",
                texts=dict(RESULTS_CONGRATS[place_key]),
                webapp_page_key="rating",
                schedule_notes=prize_sched,
            )
        )

    return specs