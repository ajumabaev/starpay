"""Telegram nudges for the weekly prize leaderboard (daily rank, countdown, channel results)."""

from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta, timezone as dt_timezone
from typing import Any

from django.db.models.functions import Coalesce
from django.utils import timezone as dj_timezone

from .broadcast_i18n import open_starpay_reply_markup, pick_locale_text, rating_reply_markup
from .broadcast_send import is_bot_block_error, send_broadcast_text, tg_api
from .leaderboards import resolve_user_timezone
from .models import (
    BuyOrder,
    PrizeContestWeek,
    PrizeLeaderboardDailyPlace,
    PrizeLeaderboardNotifyLog,
    User,
)
from .prize_leaderboard import (
    PRIZE_TZ,
    _slot_for_place,
    _slots_by_place,
    annotate_prize_entries,
    format_prize_chip,
    tashkent_week_bounds,
)
from .services import get_or_create_app_config
from .telegram_channel import parse_community_channel

logger = logging.getLogger(__name__)

DAILY_NOTIFY_HOUR = 12
DAILY_NOTIFY_MINUTE_LIMIT = 12

COUNTDOWN_WINDOWS: tuple[tuple[str, int], ...] = (
    ("countdown_24h", 24 * 3600),
    ("countdown_12h", 12 * 3600),
    ("countdown_5h", 5 * 3600),
    ("countdown_2h", 2 * 3600),
    ("countdown_1h", 3600),
    ("countdown_30m", 30 * 60),
)
COUNTDOWN_FLOOR_SECONDS = 5 * 60

DAILY_BELOW_TOP3 = {
    "en": (
        "⭐ You’re not in the top 3 of the weekly rating yet, but there’s still time. "
        "Open the rating and grab a few more purchases to climb."
    ),
    "ru": (
        "⭐ В недельном рейтинге вы пока не в тройке, но время ещё есть. "
        "Загляните в рейтинг и сделайте ещё покупку, можно подняться выше."
    ),
    "uz": (
        "⭐ Haftalik reytingda hali uchlikda emassiz, lekin vaqt bor. "
        "Reytingni oching va yana xarid qiling, yuqoriga ko‘tarilishingiz mumkin."
    ),
}

DAILY_DROP = {
    "en": (
        "📉 You dropped out of the top 3 in the weekly rating. No panic, you can still climb back. "
        "A little more spend and you’re in the race again."
    ),
    "ru": (
        "📉 Вы вышли из топ-3 недельного рейтинга. Не страшно, ещё можно подняться. "
        "Ещё покупка и снова борьба за топ."
    ),
    "uz": (
        "📉 Haftalik reytingda uchlikdan chiqdingiz. Xavotir olmang, hali ko‘tarilish mumkin. "
        "Yana xarid qiling va yana kurashda bo‘ling."
    ),
}

DAILY_SLIP = {
    "en": (
        "📉 Your rank in the weekly rating went down a step. You’re still in the game, "
        "open the rating and push back up."
    ),
    "ru": (
        "📉 Место в недельном рейтинге немного просело. Вы ещё в игре, "
        "загляните в рейтинг и отыграйте позицию."
    ),
    "uz": (
        "📉 Haftalik reytingdagi o‘rningiz biroz pasaydi. Hali imkoniyat bor, "
        "reytingni oching va o‘rnizni qaytaring."
    ),
}

DAILY_RISE = {
    "en": (
        "📈 Nice, your spot in the weekly rating went up! Keep the momentum "
        "if you want to climb even higher."
    ),
    "ru": (
        "📈 Отлично, место в недельном рейтинге поднялось! Держите темп, "
        "если хотите подняться ещё выше."
    ),
    "uz": (
        "📈 Zo‘r, haftalik reytingdagi o‘rningiz ko‘tarildi! Sur’atni saqlang, "
        "yanada yuqoriga chiqishingiz mumkin."
    ),
}

DAILY_PLACE_TEXTS: dict[int, dict[str, str]] = {
    1: {
        "en": (
            "🏆 You’re on <b>1st place</b> in the weekly rating today. Keep it up, "
            "if you don’t want anyone to take your spot, a few more purchases help."
        ),
        "ru": (
            "🏆 Сегодня вы на <b>1 месте</b> в недельном рейтинге. Так держать, "
            "чтобы никто не отобрал лидерство, можно сделать ещё покупку."
        ),
        "uz": (
            "🏆 Bugun haftalik reytingda <b>1-o‘rindasiz</b>. Shunday davom eting, "
            "o‘rnizni saqlash uchun yana xarid qilishingiz mumkin."
        ),
    },
    2: {
        "en": (
            "🥈 You’re on <b>2nd place</b> in the weekly rating, nice pace. "
            "You still have a real shot at 1st place."
        ),
        "ru": (
            "🥈 Вы на <b>2 месте</b> в недельном рейтинге, отличный темп. "
            "Шанс на первое место всё ещё жив."
        ),
        "uz": (
            "🥈 Haftalik reytingda <b>2-o‘rindasiz</b>, zo‘r sur’at. "
            "Birinchi o‘rin uchun imkoniyat bor."
        ),
    },
    3: {
        "en": (
            "🥉 <b>3rd place</b>, you’re in the prize zone. Keep going: "
            "you can move to 2nd and even fight for 1st."
        ),
        "ru": (
            "🥉 <b>3 место</b>, вы в призовой зоне. Так держать: "
            "можно подняться на 2-е и даже замахнуться на 1-е."
        ),
        "uz": (
            "🥉 <b>3-o‘rin</b>, sovrin zonasidasiz. Davom eting: "
            "2-o‘ringa ko‘tarilish va hatto 1-o‘rin uchun kurashish mumkin."
        ),
    },
}

COUNTDOWN_TEXTS: dict[str, dict[str, str]] = {
    "countdown_24h": {
        "en": "⏳ Weekly rating ends soon, about <b>24 hours</b> left!",
        "ru": "⏳ Недельный рейтинг скоро завершится, осталось около <b>24 часов</b>!",
        "uz": "⏳ Haftalik reyting tez orada tugaydi, taxminan <b>24 soat</b> qoldi!",
    },
    "countdown_12h": {
        "en": "⏳ Weekly rating is wrapping up, <b>12 hours</b> to go.",
        "ru": "⏳ Недельный рейтинг скоро закончится, осталось <b>12 часов</b>.",
        "uz": "⏳ Haftalik reyting tugash arafasida, <b>12 soat</b> qoldi.",
    },
    "countdown_5h": {
        "en": "🔥 Final stretch, <b>5 hours</b> left in the weekly rating.",
        "ru": "🔥 Финишная прямая, до конца недельного рейтинга <b>5 часов</b>.",
        "uz": "🔥 So‘nggi to‘g‘ri chiziq, haftalik reytingda <b>5 soat</b> qoldi.",
    },
    "countdown_2h": {
        "en": "⚡ <b>2 hours</b> left, last chance to climb the weekly board.",
        "ru": "⚡ Осталось <b>2 часа</b>, последний шанс подняться в рейтинге.",
        "uz": "⚡ <b>2 soat</b> qoldi, reytingda ko‘tarilish uchun oxirgi imkoniyat.",
    },
    "countdown_1h": {
        "en": "⏱️ Just <b>1 hour</b> before the weekly rating closes.",
        "ru": "⏱️ До завершения недельного рейтинга остался <b>1 час</b>.",
        "uz": "⏱️ Haftalik reyting yopilishiga <b>1 soat</b> qoldi.",
    },
    "countdown_30m": {
        "en": "🚨 Only <b>30 minutes</b> left in the weekly rating!",
        "ru": "🚨 До конца недельного рейтинга осталось <b>30 минут</b>!",
        "uz": "🚨 Haftalik reytingda atigi <b>30 daqiqa</b> qoldi!",
    },
}

RESULTS_CONGRATS: dict[str, dict[str, str]] = {
    "1": {
        "en": (
            "✨ The weekly rating has ended.\n\n"
            "🏆 Congrats on <b>1st place</b>!\n"
            "Your prize: <b>{prize}</b>\n\n"
            "Keep it up, good luck in the next ratings ✨"
        ),
        "ru": (
            "✨ Недельный рейтинг завершён.\n\n"
            "🏆 Поздравляем с <b>1 местом</b>!\n"
            "Ваш приз: <b>{prize}</b>\n\n"
            "Так держать, удачи в следующих рейтингах ✨"
        ),
        "uz": (
            "✨ Haftalik reyting yakunlandi.\n\n"
            "🏆 <b>1-o‘rin</b> bilan tabriklaymiz!\n"
            "Sovringiz: <b>{prize}</b>\n\n"
            "Shunday davom eting, keyingi reytinglarda omad ✨"
        ),
    },
    "2": {
        "en": (
            "✨ The weekly rating has ended.\n\n"
            "🥈 Congrats on <b>2nd place</b>!\n"
            "Your prize: <b>{prize}</b>\n\n"
            "Nice result, keep going. Next week you can still aim for 1st 🔥"
        ),
        "ru": (
            "✨ Недельный рейтинг завершён.\n\n"
            "🥈 Поздравляем с <b>2 местом</b>!\n"
            "Ваш приз: <b>{prize}</b>\n\n"
            "Хороший результат, так держать. В следующей неделе шанс на 1 место ещё есть 🔥"
        ),
        "uz": (
            "✨ Haftalik reyting yakunlandi.\n\n"
            "🥈 <b>2-o‘rin</b> bilan tabriklaymiz!\n"
            "Sovringiz: <b>{prize}</b>\n\n"
            "Yaxshi natija, shunday davom eting. Keyingi haftada 1-o‘ringa intilish mumkin 🔥"
        ),
    },
    "3": {
        "en": (
            "✨ The weekly rating has ended.\n\n"
            "🥉 Congrats on <b>3rd place</b>!\n"
            "Your prize: <b>{prize}</b>\n\n"
            "You’re in the prize zone. Next week you can move up to 2nd or 1st 💪"
        ),
        "ru": (
            "✨ Недельный рейтинг завершён.\n\n"
            "🥉 Поздравляем с <b>3 местом</b>!\n"
            "Ваш приз: <b>{prize}</b>\n\n"
            "Вы в призовой зоне. В следующей неделе можно подняться на 2 или 1 место 💪"
        ),
        "uz": (
            "✨ Haftalik reyting yakunlandi.\n\n"
            "🥉 <b>3-o‘rin</b> bilan tabriklaymiz!\n"
            "Sovringiz: <b>{prize}</b>\n\n"
            "Sovrin zonasidasiz. Keyingi haftada 2 yoki 1-o‘ringa ko‘tarilish mumkin 💪"
        ),
    },
    "others": {
        "en": (
            "✨ The weekly rating has ended.\n\n"
            "⭐ Thanks for joining this week.\n"
            "Prize for everyone else: <b>{prize}</b>\n\n"
            "Next week is a new chance, including for 1st place 🌟"
        ),
        "ru": (
            "✨ Недельный рейтинг завершён.\n\n"
            "⭐ Спасибо за участие в этой неделе.\n"
            "Приз всем остальным: <b>{prize}</b>\n\n"
            "В следующей неделе новый шанс, в том числе на 1 место 🌟"
        ),
        "uz": (
            "✨ Haftalik reyting yakunlandi.\n\n"
            "⭐ Bu hafta qatnashganingiz uchun rahmat.\n"
            "Qolganlar uchun sovrin: <b>{prize}</b>\n\n"
            "Keyingi haftada yangi imkoniyat, shu jumladan 1-o‘rin uchun 🌟"
        ),
    },
}

RESULTS_DM = {
    "en": "📣 Full results and prizes for the week are in our channel 🙌",
    "ru": "📣 Полные итоги и призы недели, в нашем канале 🙌",
    "uz": "📣 Haftaning to‘liq natijalari va sovrinlari, kanalimizda 🙌",
}

DAILY_LAST_VARIANT_PREFIX = "daily_last:"

CHANNEL_RESULTS_SAMPLE = (
    "🏆 <b>Итоги недельного рейтинга</b>\n"
    "(2 декабря 2025 - 8 декабря 2025)\n"
    "\n"
    "🥇 <b>Топ-3 победители:</b>\n"
    "\n"
    "1) Иван Петров - 5000 ⭐\n"
    "2) …\n"
    "3) …\n"
    "\n"
    "Всем остальным по 100 ⭐\n"
    "\n"
    "🙌 Спасибо всем за участие"
)

CHANNEL_NEW_WEEK_STARTED = (
    "🚀 <b>Новый недельный рейтинг уже начался!</b>\n"
    "\n"
    "Загляните в приложение, новая неделя только открылась 🔥"
)

CHANNEL_RESULTS_TO_NEW_WEEK_GAP_SECONDS = 2

_RU_MONTHS_GENITIVE = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)


def prize_broadcast_timing_help_text() -> str:
    from django.utils.translation import gettext as _

    return _(
        "Runs via Celery every ~5 minutes when prize leaderboard is enabled. "
        "Daily rank and countdown DMs go only to users with completed purchases in the current prize week. "
        "Daily rank DMs go at %(hour)s:00 in each user’s profile timezone (at most one per local day; "
        "repeats only when the rank category changes within the same week_key; "
        "each new Tashkent week starts with a clean streak). "
        "Countdown DMs fire once at ~24h, 12h, 5h, 2h, 1h, and 30m before the Tashkent week ends. "
        "Channel: results post (pinned), then new-week post (📱 Open). "
        "Week end DMs (participants only): personalized congrats without buttons, then channel link DM. "
        "Second DM buttons: “📣 Results in channel” + “📱 Open”."
    ) % {"hour": DAILY_NOTIFY_HOUR}


def prize_broadcast_admin_html(*, heading: str, texts: dict[str, str]) -> str:
    from django.utils.html import format_html
    from django.utils.safestring import mark_safe

    from .order_system_broadcasts import SystemBroadcastCopy, system_broadcast_admin_html

    copy = SystemBroadcastCopy(slug="", title=heading, texts=texts)
    inner = system_broadcast_admin_html(copy)
    return mark_safe(format_html("<p style=\"margin:0 0 4px\"><strong>{}</strong></p>{}", heading, inner))


def prize_broadcast_daily_admin_html() -> str:
    from django.utils.safestring import mark_safe

    parts = [
        prize_broadcast_admin_html(heading="1st place", texts=DAILY_PLACE_TEXTS[1]),
        prize_broadcast_admin_html(heading="2nd place", texts=DAILY_PLACE_TEXTS[2]),
        prize_broadcast_admin_html(heading="3rd place", texts=DAILY_PLACE_TEXTS[3]),
        prize_broadcast_admin_html(heading="Below top 3", texts=DAILY_BELOW_TOP3),
        prize_broadcast_admin_html(heading="Rank rose", texts=DAILY_RISE),
        prize_broadcast_admin_html(heading="Rank slipped (still in race)", texts=DAILY_SLIP),
        prize_broadcast_admin_html(heading="Dropped from top 3", texts=DAILY_DROP),
    ]
    return mark_safe("".join(parts))


def prize_broadcast_countdown_admin_html() -> str:
    from django.utils.safestring import mark_safe

    titles = {
        "countdown_24h": "24 hours left",
        "countdown_12h": "12 hours left",
        "countdown_5h": "5 hours left",
        "countdown_2h": "2 hours left",
        "countdown_1h": "1 hour left",
        "countdown_30m": "30 minutes left",
    }
    parts = [
        prize_broadcast_admin_html(heading=titles[key], texts=COUNTDOWN_TEXTS[key])
        for key, _ in COUNTDOWN_WINDOWS
    ]
    return mark_safe("".join(parts))


def prize_broadcast_results_admin_html() -> str:
    from django.utils.html import format_html, format_html_escape
    from django.utils.safestring import mark_safe

    dm = prize_broadcast_admin_html(
        heading="DM after congrats — channel link (with buttons)",
        texts=RESULTS_DM,
    )
    channel = format_html(
        "<p style=\"margin:12px 0 4px\"><strong>{}</strong></p>"
        "<pre style=\"white-space:pre-wrap;margin:0\">{}</pre>",
        "Channel post 1 — results (dynamic)",
        format_html_escape(CHANNEL_RESULTS_SAMPLE),
    )
    channel2 = format_html(
        "<p style=\"margin:12px 0 4px\"><strong>{}</strong></p>"
        "<pre style=\"white-space:pre-wrap;margin:0\">{}</pre>"
        "<p style=\"margin:8px 0 0\">{}</p>",
        "Channel post 2 — new week (after results)",
        format_html_escape(CHANNEL_NEW_WEEK_STARTED),
        "Button: 📱 Открыть → /rating",
    )
    return mark_safe(format_html("{}{}{}", dm, channel, channel2))


def prize_broadcast_week_end_congrats_admin_html() -> str:
    from django.utils.safestring import mark_safe

    samples = {
        "1": "5000 ⭐",
        "2": "3000 ⭐",
        "3": "6 месяцев премиум",
        "others": "100 ⭐",
    }
    titles = {
        "1": "Week end DM — 1st place (no buttons, before channel link)",
        "2": "Week end DM — 2nd place",
        "3": "Week end DM — 3rd place",
        "others": "Week end DM — other participants",
    }
    parts = []
    for key in ("1", "2", "3", "others"):
        rendered = {
            loc: (text or "").format(prize=samples[key])
            for loc, text in RESULTS_CONGRATS[key].items()
        }
        parts.append(prize_broadcast_admin_html(heading=titles[key], texts=rendered))
    return mark_safe("".join(parts))


def _prize_enabled(cfg) -> bool:
    return bool(cfg and getattr(cfg, "prize_leaderboard_enabled", False))


def prize_rank_by_user(
    starts_at: datetime,
    ends_at: datetime,
    *,
    scope: str,
) -> dict[int, int]:
    from .leaderboards import cached_top_buyers

    ranked = cached_top_buyers(starts_at, ends_at, scope=scope)
    return {int(row["user_id"]): index + 1 for index, row in enumerate(ranked)}


def participant_user_ids(starts_at: datetime, ends_at: datetime) -> set[int]:
    """Users with at least one completed buy order in the prize week window (on the weekly board)."""
    ids = (
        BuyOrder.objects.filter(status=BuyOrder.STATUS_COMPLETED, user_id__isnull=False)
        .alias(spent_at=Coalesce("completed_at", "updated_at"))
        .filter(spent_at__gte=starts_at, spent_at__lt=ends_at)
        .values_list("user_id", flat=True)
        .distinct()
    )
    return {int(uid) for uid in ids}


def channel_public_message_link(*, community_url: str, message_id: int) -> str | None:
    chat = parse_community_channel(community_url)
    if not chat or not message_id:
        return None
    if chat.startswith("@"):
        return f"https://t.me/{chat[1:]}/{int(message_id)}"
    cid = chat
    if cid.startswith("-100"):
        cid = cid[4:]
    elif cid.startswith("-"):
        cid = cid[1:]
    return f"https://t.me/c/{cid}/{int(message_id)}"


def _claim_notify(*, user_id: int, week_key: str, notify_key: str) -> bool:
    """Return True when this send is allowed (first time)."""
    try:
        PrizeLeaderboardNotifyLog.objects.create(
            user_id=user_id,
            week_key=week_key,
            notify_key=notify_key,
        )
        return True
    except Exception:  # noqa: BLE001
        return False


def compute_daily_variant(*, place: int, prev_place: int | None) -> str:
    """Single daily DM category (one per local day when sent)."""
    prev = int(prev_place) if prev_place is not None and prev_place > 0 else 0
    cur = int(place) if place > 0 else 0

    if 1 <= prev <= 3 and (cur <= 0 or cur > 3):
        return "drop"
    if prev > 0 and cur > 0 and cur < prev:
        return "rise"
    if prev > 0 and cur > 0 and cur > prev and not (1 <= prev <= 3 and (cur <= 0 or cur > 3)):
        return "slip"
    if cur in (1, 2, 3):
        return f"hold:{cur}"
    return "below"


def _in_top3(place: int) -> bool:
    return place in (1, 2, 3)


def _is_same_streak_state(*, variant: str, prev_place: int | None, place: int) -> bool:
    """Yesterday and today are the same 'stuck' bucket (hold 1–3 or below top 3)."""
    if variant.startswith("hold:"):
        try:
            held = int(variant.split(":", 1)[1])
        except (IndexError, ValueError):
            return False
        return prev_place == held and place == held
    if variant == "below":
        prev_ok = prev_place is not None and not _in_top3(prev_place)
        cur_ok = not _in_top3(place)
        return prev_ok and cur_ok
    return False


def _last_sent_daily_variant(*, user_id: int, week_key: str) -> str | None:
    """Last daily rank category messaged this prize week (isolated per ``week_key``)."""
    prefix = DAILY_LAST_VARIANT_PREFIX
    row = (
        PrizeLeaderboardNotifyLog.objects.filter(
            user_id=user_id,
            week_key=week_key,
            notify_key__startswith=prefix,
        )
        .order_by("-sent_at")
        .values_list("notify_key", flat=True)
        .first()
    )
    if not row:
        return None
    return str(row)[len(prefix) :]


def should_send_daily_rank_dm(
    *,
    user_id: int,
    week_key: str,
    variant: str,
    prev_place: int | None,
    place: int,
) -> bool:
    """One DM per local day; streak dedupe scoped to ``week_key`` only."""
    last = _last_sent_daily_variant(user_id=user_id, week_key=week_key)
    if not _is_same_streak_state(variant=variant, prev_place=prev_place, place=place):
        return True
    return last != variant


def _record_daily_variant_sent(*, user_id: int, week_key: str, variant: str) -> None:
    """Remember last category for this prize week (allows repeating hold:1 after rise in same week)."""
    prefix = DAILY_LAST_VARIANT_PREFIX
    try:
        PrizeLeaderboardNotifyLog.objects.filter(
            user_id=user_id,
            week_key=week_key,
            notify_key__startswith=prefix,
        ).delete()
        PrizeLeaderboardNotifyLog.objects.create(
            user_id=user_id,
            week_key=week_key,
            notify_key=f"{prefix}{variant}",
        )
    except Exception:  # noqa: BLE001
        pass


def _daily_message_for_variant(*, locale: str | None, variant: str) -> str:
    if variant == "drop":
        return pick_locale_text(DAILY_DROP, locale)
    if variant == "rise":
        return pick_locale_text(DAILY_RISE, locale)
    if variant == "slip":
        return pick_locale_text(DAILY_SLIP, locale)
    if variant == "below":
        return pick_locale_text(DAILY_BELOW_TOP3, locale)
    if variant.startswith("hold:"):
        try:
            place_num = int(variant.split(":", 1)[1])
        except (IndexError, ValueError):
            place_num = 0
        if place_num in DAILY_PLACE_TEXTS:
            return pick_locale_text(DAILY_PLACE_TEXTS[place_num], locale)
    return pick_locale_text(DAILY_BELOW_TOP3, locale)


def _save_daily_place(
    *,
    user: User,
    contest_week: PrizeContestWeek,
    week_key: str,
    local_date: date,
    place: int,
) -> None:
    PrizeLeaderboardDailyPlace.objects.update_or_create(
        user=user,
        week_key=week_key,
        local_date=local_date,
        defaults={
            "contest_week": contest_week,
            "place": place,
        },
    )


def _bot_dm_plain(*, user: User, text: str) -> bool:
    """Telegram DM without inline keyboard."""
    if not user.telegram_id or user.bot_blocked:
        return False
    if not (text or "").strip():
        return False
    cfg = get_or_create_app_config()
    if not cfg.is_runnable() or not cfg.bot_token:
        return False
    try:
        send_broadcast_text(
            token=cfg.bot_token,
            chat_id=int(user.telegram_id),
            text=text,
            parse_mode="HTML",
            reply_markup=None,
        )
        return True
    except Exception as exc:  # noqa: BLE001
        if is_bot_block_error(exc):
            logger.info("prize_notify_blocked user=%s", user.pk)
        else:
            logger.warning("prize_notify_failed user=%s err=%s", user.pk, str(exc)[:200])
        return False


def _bot_dm(
    *,
    user: User,
    text: str,
    page_key: str = "rating",
    results_url: str | None = None,
) -> bool:
    if not user.telegram_id or user.bot_blocked:
        return False
    if not (text or "").strip():
        return False
    cfg = get_or_create_app_config()
    if not cfg.is_runnable() or not cfg.bot_token:
        return False
    locale = user.locale
    if results_url:
        markup = rating_reply_markup(locale, url=results_url)
    else:
        markup = open_starpay_reply_markup(locale, page_key=page_key)
    try:
        send_broadcast_text(
            token=cfg.bot_token,
            chat_id=int(user.telegram_id),
            text=text,
            parse_mode="HTML",
            reply_markup=markup,
        )
        return True
    except Exception as exc:  # noqa: BLE001
        if is_bot_block_error(exc):
            logger.info("prize_notify_blocked user=%s", user.pk)
        else:
            logger.warning("prize_notify_failed user=%s err=%s", user.pk, str(exc)[:200])
        return False


def _format_prize_week_day_ru(dt: datetime) -> str:
    local = dt.astimezone(PRIZE_TZ)
    month = _RU_MONTHS_GENITIVE[local.month - 1]
    return f"{local.day} {month} {local.year}"


def _prize_week_date_range_ru(week: PrizeContestWeek) -> tuple[str, str]:
    start = week.starts_at
    end_inclusive = week.ends_at - timedelta(seconds=1)
    return _format_prize_week_day_ru(start), _format_prize_week_day_ru(end_inclusive)


def _format_channel_premium_ru(months: int) -> str:
    m = int(months or 0)
    if m == 12:
        return "1 год премиум"
    if m == 6:
        return "6 месяцев премиум"
    if m == 3:
        return "3 месяца премиум"
    if m == 1:
        return "1 месяц премиум"
    if m > 0:
        return f"{m} месяцев премиум"
    return ""


def _format_channel_prize_display(slot) -> str:
    """Channel copy: stars as ``{amount} ⭐``, premium in full RU, other kinds use chip/override."""
    from .models import PrizeSlotConfig

    if slot is None:
        return ""
    override = (getattr(slot, "label_override", None) or "").strip()
    if override:
        return override
    kind = getattr(slot, "kind", None)
    if kind == PrizeSlotConfig.KIND_STARS:
        amount = int(getattr(slot, "stars_amount", 0) or 0)
        if amount > 0:
            return f"{amount} ⭐"
        return ""
    if kind == PrizeSlotConfig.KIND_PREMIUM:
        return _format_channel_premium_ru(int(getattr(slot, "premium_months", 0) or 0))
    label, _, _ = format_prize_chip(slot)
    return (label or "").strip()


def _prize_label_for_slot(slots: dict, place: int) -> str:
    slot = _slot_for_place(place, slots)
    return _format_channel_prize_display(slot)


def _final_rank_by_user(week: PrizeContestWeek) -> dict[int, int]:
    from .leaderboards import _top_buyers

    ranked = _top_buyers(week.starts_at, week.ends_at)
    return {int(row["user_id"]): index + 1 for index, row in enumerate(ranked)}


def _prize_label_for_final_place(*, slots: dict, place: int) -> str:
    from .models import PrizeSlotConfig

    if place in (1, 2, 3):
        return _prize_label_for_slot(slots, place)
    return _prize_label_for_slot(slots, PrizeSlotConfig.PLACE_OTHERS)


def render_results_congrats_text(*, locale: str | None, place: int, prize: str) -> str:
    key = str(place) if place in (1, 2, 3) else "others"
    template = pick_locale_text(RESULTS_CONGRATS[key], locale)
    display_prize = (prize or "").strip() or "—"
    return template.format(prize=display_prize)


def build_channel_results_html(*, week: PrizeContestWeek) -> str:
    from .leaderboards import _top_buyers
    from .models import PrizeSlotConfig

    slots = _slots_by_place()
    ranked = annotate_prize_entries(_top_buyers(week.starts_at, week.ends_at))
    date_from, date_to = _prize_week_date_range_ru(week)
    lines = [
        "🏆 <b>Итоги недельного рейтинга</b>",
        f"({date_from} - {date_to})",
        "",
        "🥇 <b>Топ-3 победители:</b>",
        "",
    ]

    for place in (1, 2, 3):
        row = ranked[place - 1] if len(ranked) >= place else None
        prize = _prize_label_for_slot(slots, place)
        if row:
            name = (row.get("name") or "User")[:64]
            if not prize:
                prize = (row.get("prize_label") or "").strip()
        else:
            name = "—"
        lines.append(f"{place}) {name} - {prize or '—'}")

    others_label = _prize_label_for_slot(slots, PrizeSlotConfig.PLACE_OTHERS)
    if others_label:
        lines.extend(["", f"Всем остальным по {others_label}"])

    lines.extend(["", "🙌 Спасибо всем за участие"])

    text = "\n".join(lines)
    return text[:3900]


def _pin_channel_message(*, token: str, chat: str, message_id: int) -> bool:
    """Pin weekly results in the community channel (bot needs pin permission)."""
    if not message_id:
        return False
    try:
        tg_api(
            token,
            "pinChatMessage",
            {
                "chat_id": chat,
                "message_id": int(message_id),
                "disable_notification": True,
            },
        )
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "prize_results_pin_failed chat=%s msg=%s err=%s",
            chat,
            message_id,
            str(exc)[:200],
        )
        return False


def _post_channel_new_week_rating_announcement(*, token: str, chat: str) -> bool:
    """Second channel message right after weekly results."""
    markup = open_starpay_reply_markup("ru", page_key="rating")
    body: dict[str, Any] = {
        "chat_id": chat,
        "text": CHANNEL_NEW_WEEK_STARTED,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if markup:
        body["reply_markup"] = markup
    try:
        tg_api(token, "sendMessage", body)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("prize_new_week_channel_failed err=%s", str(exc)[:200])
        return False


def publish_prize_week_results(*, week_id: int) -> dict[str, Any]:
    cfg = get_or_create_app_config()
    if not _prize_enabled(cfg):
        return {"skipped": "disabled"}

    week = PrizeContestWeek.objects.filter(pk=week_id).first()
    if not week:
        return {"skipped": "missing_week"}
    if week.results_channel_message_id:
        return {"skipped": "already_posted", "message_id": week.results_channel_message_id}

    community = (cfg.community_url or "").strip()
    chat = parse_community_channel(community)
    token = (cfg.bot_token or "").strip()
    if not chat or not token:
        return {"skipped": "no_channel"}

    text = build_channel_results_html(week=week)
    try:
        result = tg_api(
            token,
            "sendMessage",
            {
                "chat_id": chat,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("prize_results_channel_failed week=%s err=%s", week.week_key, str(exc)[:200])
        return {"ok": False, "error": str(exc)[:200]}

    message_id = int(result.get("message_id") or 0)
    chat_id = result.get("chat", {}).get("id") if isinstance(result.get("chat"), dict) else None
    week.results_channel_message_id = message_id or None
    week.results_channel_chat_id = int(chat_id) if chat_id is not None else None
    week.save(update_fields=["results_channel_message_id", "results_channel_chat_id", "updated_at"])

    pinned = _pin_channel_message(token=token, chat=chat, message_id=message_id)

    time.sleep(CHANNEL_RESULTS_TO_NEW_WEEK_GAP_SECONDS)
    new_week_posted = _post_channel_new_week_rating_announcement(token=token, chat=chat)

    link = channel_public_message_link(community_url=community, message_id=message_id)
    dm_stats = notify_prize_results_dms(week=week, results_url=link)
    return {
        "ok": True,
        "message_id": message_id,
        "results_pinned": pinned,
        "new_week_channel_post": new_week_posted,
        **dm_stats,
    }


def notify_prize_results_dms(*, week: PrizeContestWeek, results_url: str | None) -> dict[str, int]:
    """Congrats DM (no buttons) then channel-link DM — participants of this week only."""
    user_ids = participant_user_ids(week.starts_at, week.ends_at)
    if not user_ids:
        return {"congrats_sent": 0, "dm_sent": 0}

    slots = _slots_by_place()
    rank_map = _final_rank_by_user(week)
    congrats_sent = 0
    final_sent = 0

    for user in User.objects.filter(id__in=user_ids, telegram_id__isnull=False, bot_blocked=False):
        place = int(rank_map.get(int(user.id), 0))
        prize = _prize_label_for_final_place(slots=slots, place=place)

        if _claim_notify(
            user_id=int(user.id),
            week_key=week.week_key,
            notify_key="results_congrats",
        ):
            congrats = render_results_congrats_text(
                locale=user.locale,
                place=place,
                prize=prize,
            )
            if _bot_dm_plain(user=user, text=congrats):
                congrats_sent += 1

        if not _claim_notify(
            user_id=int(user.id),
            week_key=week.week_key,
            notify_key="results_final",
        ):
            continue
        text = pick_locale_text(RESULTS_DM, user.locale)
        if _bot_dm(user=user, text=text, results_url=results_url):
            final_sent += 1

    return {"congrats_sent": congrats_sent, "dm_sent": final_sent}


def process_prize_leaderboard_notifications(*, now: datetime | None = None) -> dict[str, Any]:
    """Daily noon-local rank nudges + pre-deadline countdowns for the open prize week."""
    cfg = get_or_create_app_config()
    if not _prize_enabled(cfg):
        return {"ok": True, "skipped": "disabled"}

    aware_now = now or dj_timezone.now()
    if dj_timezone.is_naive(aware_now):
        aware_now = dj_timezone.make_aware(aware_now, dt_timezone.utc)

    week_key, starts_at, ends_at = tashkent_week_bounds(now=aware_now)
    if aware_now >= ends_at:
        return {"ok": True, "skipped": "week_ended"}

    from .prize_leaderboard import ensure_current_open_week

    contest_week = ensure_current_open_week(now=aware_now)
    if not contest_week:
        return {"ok": True, "skipped": "no_week"}

    scope = f"prize:{week_key}"
    rank_map = prize_rank_by_user(starts_at, ends_at, scope=scope)
    target_ids = participant_user_ids(starts_at, ends_at)
    if not target_ids:
        return {"ok": True, "week_key": week_key, "daily_sent": 0, "countdown_sent": 0, "skipped": "no_participants"}

    daily_sent = countdown_sent = 0

    remaining = max(0, int((ends_at - aware_now).total_seconds()))

    for user in User.objects.filter(id__in=target_ids, telegram_id__isnull=False, bot_blocked=False):
        tz = resolve_user_timezone(user)
        local_now = aware_now.astimezone(tz)
        local_today = local_now.date()

        if (
            local_now.hour == DAILY_NOTIFY_HOUR
            and local_now.minute < DAILY_NOTIFY_MINUTE_LIMIT
        ):
            place = rank_map.get(int(user.id), 0)
            yesterday = local_today - timedelta(days=1)
            prev_row = (
                PrizeLeaderboardDailyPlace.objects.filter(
                    user_id=user.id,
                    week_key=week_key,
                    local_date=yesterday,
                )
                .values_list("place", flat=True)
                .first()
            )
            prev_place = int(prev_row) if prev_row is not None else None
            variant = compute_daily_variant(place=place, prev_place=prev_place)
            notify_key = f"daily:{local_today.isoformat()}"

            if _claim_notify(
                user_id=int(user.id),
                week_key=week_key,
                notify_key=notify_key,
            ):
                if should_send_daily_rank_dm(
                    user_id=int(user.id),
                    week_key=week_key,
                    variant=variant,
                    prev_place=prev_place,
                    place=place,
                ):
                    text = _daily_message_for_variant(locale=user.locale, variant=variant)
                    if _bot_dm(user=user, text=text):
                        daily_sent += 1
                        _record_daily_variant_sent(
                            user_id=int(user.id),
                            week_key=week_key,
                            variant=variant,
                        )
                _save_daily_place(
                    user=user,
                    contest_week=contest_week,
                    week_key=week_key,
                    local_date=local_today,
                    place=place,
                )

    for key, threshold in COUNTDOWN_WINDOWS:
        lower = max(0, threshold - COUNTDOWN_FLOOR_SECONDS)
        if not (lower < remaining <= threshold):
            continue
        texts = COUNTDOWN_TEXTS.get(key)
        if not texts:
            continue
        for user in User.objects.filter(
            id__in=target_ids, telegram_id__isnull=False, bot_blocked=False
        ):
            notify_key = key
            if not _claim_notify(user_id=int(user.id), week_key=week_key, notify_key=notify_key):
                continue
            text = pick_locale_text(texts, user.locale)
            if _bot_dm(user=user, text=text):
                countdown_sent += 1
        break

    return {
        "ok": True,
        "week_key": week_key,
        "daily_sent": daily_sent,
        "countdown_sent": countdown_sent,
        "remaining_seconds": remaining,
    }