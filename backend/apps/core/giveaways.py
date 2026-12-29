"""Giveaway entry, ticket-pool draw, and inventory payout."""

from __future__ import annotations

import hashlib
import logging
import secrets
from typing import Any

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F, Prefetch, Sum
from django.utils import timezone

from .domain_events import (
    GIVEAWAY_CANCELLED,
    GIVEAWAY_COMPLETED,
    GIVEAWAY_TICKETS_SPENT,
    INVENTORY_CHANGED,
)
from .event_bus import publish_user_event
from .exceptions import ClientError
from .giveaway_tickets import get_or_create_ticket_balance
from .leaderboards import _attach_avatar_urls, _display_name
from .models import (
    Giveaway,
    GiveawayEntry,
    GiveawayParticipation,
    GiveawayPrize,
    GiveawayTicketBalance,
    GiveawayWinner,
    TelegramGift,
    User,
    UserGift,
)

logger = logging.getLogger(__name__)

PREVIEW_PRIZE_COUNT = 3
TOP_PARTICIPANTS_LIMIT = 100
MAX_TICKETS_PER_ENTRY = 10_000


_PRIZE_SELECT_RELATED = (
    "telegram_gift",
    "telegram_gift__media_revision",
    "telegram_gift__media_revision__preview",
    "telegram_gift__media_revision__thumb",
    "telegram_gift__media_revision__animated",
    "snapshot_media_revision",
    "snapshot_media_revision__preview",
    "snapshot_media_revision__thumb",
    "snapshot_media_revision__animated",
)

_SNAPSHOT_UPDATE_FIELDS = (
    "snapshot_taken_at",
    "snapshot_telegram_gift_id",
    "snapshot_star_count",
    "snapshot_title_en",
    "snapshot_title_ru",
    "snapshot_title_uz",
    "snapshot_is_animated",
    "snapshot_media_revision",
    "snapshot_preview_url",
    "snapshot_thumb_url",
    "snapshot_animated_url",
)


def _prize_queryset():
    return GiveawayPrize.objects.select_related(*_PRIZE_SELECT_RELATED).order_by(
        "sort_order", "created_at"
    )


def _pattern_color(gift_id: str) -> str:
    digest = hashlib.md5((gift_id or "").encode("utf-8")).hexdigest()[:6]
    return f"#{digest}"


def _resolve_snapshot_title(row: GiveawayPrize, locale: str) -> str:
    loc = (locale or "en").lower()[:2]
    mapping = {
        "en": row.snapshot_title_en,
        "ru": row.snapshot_title_ru,
        "uz": row.snapshot_title_uz,
    }
    primary = (mapping.get(loc) or "").strip()
    if primary:
        return primary
    for key in ("en", "ru", "uz"):
        val = (mapping.get(key) or "").strip()
        if val:
            return val
    gift_id = (row.snapshot_telegram_gift_id or "").strip()
    if gift_id:
        return gift_id
    gift = getattr(row, "telegram_gift", None)
    return gift.gift_id if gift is not None else ""


def _serialize_prize_row(row: GiveawayPrize, *, locale: str) -> dict[str, Any]:
    if row.snapshot_taken_at:
        from .gift_media_proxy import resolve_loaded_gift_snapshot_media_urls

        gift = row.telegram_gift
        media = resolve_loaded_gift_snapshot_media_urls(
            telegram_gift=gift,
            media_revision=row.snapshot_media_revision,
            preview_url=row.snapshot_preview_url,
            thumb_url=row.snapshot_thumb_url,
            animated_url=row.snapshot_animated_url,
        )
        preview = (media.get("preview_url") or "").strip()
        thumb = (media.get("thumb_url") or "").strip()
        gift_id = (row.snapshot_telegram_gift_id or "").strip() or (
            gift.gift_id if gift is not None else ""
        )
        return {
            "id": str(row.id),
            "title": _resolve_snapshot_title(row, locale),
            "preview_url": preview or None,
            "thumb_url": thumb or preview or None,
            "is_animated": bool(row.snapshot_is_animated),
            "pattern_color": _pattern_color(gift_id),
        }

    from .gift_media_proxy import gift_public_media_urls

    gift = row.telegram_gift
    media = gift_public_media_urls(gift)
    preview = (media.get("preview_url") or "").strip()
    thumb = (media.get("thumb_url") or "").strip()
    return {
        "id": str(row.id),
        "title": gift.resolve_title(locale),
        "preview_url": preview or None,
        "thumb_url": thumb or preview or None,
        "is_animated": bool(gift.is_animated),
        "pattern_color": _pattern_color(gift.gift_id),
    }


def _snapshot_giveaway_prizes(giveaway: Giveaway) -> None:
    from .gift_media_proxy import resolve_loaded_gift_snapshot_media_urls

    prizes = list(
        GiveawayPrize.objects.filter(giveaway=giveaway).select_related(
            "telegram_gift",
            "telegram_gift__media_revision",
            "telegram_gift__media_revision__preview",
            "telegram_gift__media_revision__thumb",
            "telegram_gift__media_revision__animated",
        )
    )
    now = timezone.now()
    to_update: list[GiveawayPrize] = []
    for prize in prizes:
        if prize.snapshot_taken_at is not None:
            continue
        gift = prize.telegram_gift
        rev = gift.media_revision if gift is not None else None
        media = resolve_loaded_gift_snapshot_media_urls(
            telegram_gift=gift,
            media_revision=rev,
        )
        prize.snapshot_taken_at = now
        prize.snapshot_telegram_gift_id = ((gift.gift_id if gift is not None else "") or "")[:64]
        prize.snapshot_star_count = int(gift.star_count) if gift is not None else None
        prize.snapshot_title_en = ((gift.title_en if gift is not None else "") or "")[:128]
        prize.snapshot_title_ru = ((gift.title_ru if gift is not None else "") or "")[:128]
        prize.snapshot_title_uz = ((gift.title_uz if gift is not None else "") or "")[:128]
        prize.snapshot_is_animated = bool(gift.is_animated) if gift is not None else None
        prize.snapshot_media_revision = rev
        prize.snapshot_preview_url = (media.get("preview_url") or "")[:512]
        prize.snapshot_thumb_url = (media.get("thumb_url") or "")[:512]
        prize.snapshot_animated_url = (media.get("animated_url") or "")[:512]
        to_update.append(prize)
    if to_update:
        GiveawayPrize.objects.bulk_update(to_update, list(_SNAPSHOT_UPDATE_FIELDS))


def _entry_open(giveaway: Giveaway, *, now=None) -> bool:
    at = now if now is not None else timezone.now()
    return giveaway.status == Giveaway.STATUS_ACTIVE and giveaway.ends_at > at


def _giveaway_flags(giveaway: Giveaway, *, now=None) -> dict[str, bool]:
    at = now if now is not None else timezone.now()
    if giveaway.status == Giveaway.STATUS_CANCELLED:
        return {"entry_open": False, "drawing_pending": False}
    entry_open = _entry_open(giveaway, now=at)
    completed = giveaway.status == Giveaway.STATUS_COMPLETED
    return {
        "entry_open": entry_open,
        "drawing_pending": not completed and not entry_open,
    }


def _public_status(giveaway: Giveaway) -> str:
    if giveaway.status == Giveaway.STATUS_COMPLETED:
        return "completed"
    if giveaway.status == Giveaway.STATUS_CANCELLED:
        return "cancelled"
    return "active"


def _is_terminal_giveaway(giveaway: Giveaway) -> bool:
    return giveaway.status in (Giveaway.STATUS_COMPLETED, Giveaway.STATUS_CANCELLED)


def _user_entry_ticket_total(giveaway_id, user_id: int) -> int:
    total = (
        GiveawayEntry.objects.filter(giveaway_id=giveaway_id, user_id=user_id).aggregate(
            t=Sum("tickets")
        )["t"]
        or 0
    )
    return int(total)


def _entry_tickets_by_giveaway(user: User) -> dict[str, int]:
    if not user or not user.is_authenticated:
        return {}
    return {
        str(row["giveaway_id"]): int(row["total"] or 0)
        for row in GiveawayEntry.objects.filter(user=user)
        .values("giveaway_id")
        .annotate(total=Sum("tickets"))
    }


def _burn_giveaway_pool_tickets(giveaway: Giveaway) -> None:
    """All tickets for this giveaway are consumed after the draw (pool entries cleared)."""
    GiveawayParticipation.objects.filter(giveaway=giveaway).update(tickets_total=0)


def normalize_locale(language_code: str | None) -> str:
    raw = (language_code or "").strip().lower().replace("_", "-")
    primary = raw.split("-", 1)[0] if raw else "en"
    return primary if primary in {"en", "ru", "uz"} else "en"


def locale_from_request(request) -> str:
    accept = (request.headers.get("Accept-Language") or "").split(",")[0].strip()
    return normalize_locale(accept or "en")


def list_giveaways_for_user(
    user: User,
    *,
    status: str,
    scope: str,
    sort: str,
    locale: str,
) -> list[dict[str, Any]]:
    qs = Giveaway.objects.filter(
        status__in=(
            Giveaway.STATUS_ACTIVE,
            Giveaway.STATUS_COMPLETED,
            Giveaway.STATUS_CANCELLED,
        ),
    )
    if status == "completed":
        qs = qs.filter(status__in=(Giveaway.STATUS_COMPLETED, Giveaway.STATUS_CANCELLED))
    else:
        qs = qs.filter(status=Giveaway.STATUS_ACTIVE)

    tickets_by_giveaway = _entry_tickets_by_giveaway(user)
    joined_ids = {gid for gid, total in tickets_by_giveaway.items() if total > 0}
    if scope == "mine":
        if not joined_ids:
            return []
        qs = qs.filter(id__in=joined_ids)

    qs = qs.prefetch_related(
        Prefetch(
            "prizes",
            queryset=_prize_queryset(),
        )
    )

    if sort == "pool":
        qs = qs.order_by("-ticket_pool_total", "-ends_at")
    elif status == "completed":
        qs = qs.order_by("-ends_at", "-created_at")
    else:
        qs = qs.order_by("ends_at", "-created_at")

    now = timezone.now()
    items: list[dict[str, Any]] = []
    for gw in qs:
        drew = False
        if _giveaway_flags(gw, now=now)["drawing_pending"]:
            if run_giveaway_draw_if_due(str(gw.id)):
                gw.refresh_from_db()
                drew = True
        prizes = (
            list(_prize_queryset().filter(giveaway_id=gw.id)) if drew else list(gw.prizes.all())
        )
        preview = [_serialize_prize_row(p, locale=locale) for p in prizes[:PREVIEW_PRIZE_COUNT]]
        flags = _giveaway_flags(gw, now=now)
        cancelled = gw.status == Giveaway.STATUS_CANCELLED
        items.append(
            {
                "id": str(gw.id),
                "prize_count": len(prizes),
                "prizes_preview": preview,
                "ticket_pool_total": 0 if cancelled else int(gw.ticket_pool_total or 0),
                "ends_at": gw.ends_at.isoformat(),
                "status": _public_status(gw),
                "joined": str(gw.id) in joined_ids,
                "your_tickets": 0 if cancelled else int(tickets_by_giveaway.get(str(gw.id), 0)),
                "entry_open": flags["entry_open"],
                "drawing_pending": flags["drawing_pending"],
            }
        )
    return items


def _giveaway_detail_queryset():
    return Giveaway.objects.filter(
        status__in=(
            Giveaway.STATUS_ACTIVE,
            Giveaway.STATUS_COMPLETED,
            Giveaway.STATUS_CANCELLED,
        ),
    ).prefetch_related(
        Prefetch(
            "prizes",
            queryset=_prize_queryset(),
        ),
        Prefetch(
            "winners",
            queryset=GiveawayWinner.objects.select_related(
                "user",
                "giveaway_prize",
                *[f"giveaway_prize__{rel}" for rel in _PRIZE_SELECT_RELATED],
            ).order_by("place", "pk"),
        ),
    )


def run_giveaway_draw_if_due(giveaway_id: str) -> bool:
    """Synchronously draw when ends_at passed (idempotent). Returns True if draw ran."""
    now = timezone.now()
    row = (
        Giveaway.objects.filter(pk=giveaway_id)
        .only("id", "status", "ends_at", "drawn_at")
        .first()
    )
    if row is None or row.drawn_at is not None:
        return False
    if row.status != Giveaway.STATUS_ACTIVE or row.ends_at > now:
        return False
    result = draw_giveaway(giveaway_id)
    return bool(result.get("ok")) and not result.get("skipped")


def get_giveaway_detail(giveaway_id: str, user: User, *, locale: str) -> dict[str, Any]:
    run_giveaway_draw_if_due(giveaway_id)
    try:
        gw = _giveaway_detail_queryset().get(pk=giveaway_id)
    except Giveaway.DoesNotExist as exc:
        raise ClientError("NOT_FOUND", "Giveaway not found", 404) from exc

    prizes = list(gw.prizes.all())
    cancelled = gw.status == Giveaway.STATUS_CANCELLED
    entry_tickets = (
        _user_entry_ticket_total(gw.id, user.id) if user and user.is_authenticated else 0
    )
    your_tickets = 0 if cancelled else entry_tickets
    joined = entry_tickets > 0

    top_rows: list[dict[str, Any]] = []
    if _is_terminal_giveaway(gw):
        entry_top = list(
            GiveawayEntry.objects.filter(giveaway=gw)
            .values("user_id")
            .annotate(tickets=Sum("tickets"))
            .order_by("-tickets", "user_id")[:TOP_PARTICIPANTS_LIMIT]
        )
        participant_count = (
            GiveawayEntry.objects.filter(giveaway=gw).values("user_id").distinct().count()
        )
        users = User.objects.in_bulk([int(row["user_id"]) for row in entry_top])
        for rank, row in enumerate(entry_top, start=1):
            uid = int(row["user_id"])
            top_rows.append(
                {
                    "user_id": uid,
                    "rank": rank,
                    "name": _display_name(users[uid]),
                    "tickets": int(row["tickets"] or 0),
                }
            )
    else:
        participations = list(
            GiveawayParticipation.objects.filter(giveaway=gw, tickets_total__gt=0)
            .select_related("user")
            .order_by("-tickets_total", "first_entered_at")[:TOP_PARTICIPANTS_LIMIT]
        )
        participant_count = GiveawayParticipation.objects.filter(giveaway=gw, tickets_total__gt=0).count()
        for rank, part in enumerate(participations, start=1):
            top_rows.append(
                {
                    "user_id": int(part.user_id),
                    "rank": rank,
                    "name": _display_name(part.user),
                    "tickets": int(part.tickets_total),
                }
            )
    top_total = min(TOP_PARTICIPANTS_LIMIT, participant_count)
    top_rows = _attach_avatar_urls(top_rows)

    flags = _giveaway_flags(gw)
    detail: dict[str, Any] = {
        "id": str(gw.id),
        "prize_count": len(prizes),
        "prizes_preview": [_serialize_prize_row(p, locale=locale) for p in prizes[:PREVIEW_PRIZE_COUNT]],
        "ticket_pool_total": 0 if cancelled else int(gw.ticket_pool_total or 0),
        "ends_at": gw.ends_at.isoformat(),
        "status": _public_status(gw),
        "joined": joined,
        "your_tickets": your_tickets,
        "entry_open": flags["entry_open"],
        "drawing_pending": flags["drawing_pending"],
        "participant_count": participant_count,
        "prizes": [_serialize_prize_row(p, locale=locale) for p in prizes],
        "top_participants": [
            {
                "rank": row["rank"],
                "user_id": row["user_id"],
                "name": row["name"],
                "photo_url": row.get("photo_url"),
                "tickets": row["tickets"],
            }
            for row in top_rows
        ],
        "top_participants_total": top_total,
        "min_tickets_per_entry": int(gw.min_tickets_per_entry or 1),
    }

    if gw.status == Giveaway.STATUS_COMPLETED:
        # Fixed at draw time (place = prize trigger #). Never reshuffle per request/user.
        winner_rows = list(gw.winners.all())
        winners_out: list[dict[str, Any]] = []
        for win in winner_rows:
            prize_row = _serialize_prize_row(win.giveaway_prize, locale=locale)
            winners_out.append(
                {
                    "id": str(win.id),
                    "place": int(win.place),
                    "user_id": int(win.user_id),
                    "name": _display_name(win.user),
                    "photo_url": None,
                    "prize_title": prize_row["title"],
                    "prize_preview_url": prize_row.get("preview_url"),
                    "prize_thumb_url": prize_row.get("thumb_url"),
                }
            )
        if winners_out:
            from .user_profile_photo import user_avatar_leaderboard_url

            users = User.objects.in_bulk([w.user_id for w in winner_rows])
            for row, win in zip(winners_out, winner_rows, strict=True):
                u = users.get(win.user_id)
                row["photo_url"] = user_avatar_leaderboard_url(u) if u else None
        detail["winners"] = winners_out

    return detail


def spend_tickets_for_entry(
    user: User,
    giveaway: Giveaway,
    tickets: int,
    *,
    idempotency_key: str = "",
) -> dict[str, Any]:
    tickets = int(tickets or 0)
    if tickets <= 0:
        raise ClientError("INVALID_TICKETS", "Ticket count must be positive", 400)
    if tickets > MAX_TICKETS_PER_ENTRY:
        raise ClientError("INVALID_TICKETS", "Too many tickets per entry", 400)

    min_t = int(giveaway.min_tickets_per_entry or 1)
    if tickets < min_t:
        raise ClientError("INVALID_TICKETS", f"Minimum {min_t} tickets per entry", 400)

    if giveaway.status != Giveaway.STATUS_ACTIVE:
        raise ClientError("GIVEAWAY_NOT_ACTIVE", "Giveaway is not active", 400)

    now = timezone.now()
    if giveaway.ends_at <= now:
        raise ClientError("GIVEAWAY_ENDED", "Giveaway has ended", 400)

    idem = (idempotency_key or "").strip()

    def _idempotent_response(entry: GiveawayEntry) -> dict[str, Any]:
        bal = get_or_create_ticket_balance(user)
        part = GiveawayParticipation.objects.filter(giveaway_id=entry.giveaway_id, user=user).first()
        pool_user = int(part.tickets_total or 0) if part else 0
        giveaway.refresh_from_db(fields=["ticket_pool_total"])
        return {
            "ok": True,
            "available": int(bal.available or 0),
            "tickets_in_pool": int(giveaway.ticket_pool_total or 0),
            "your_tickets": pool_user,
            "idempotent": True,
        }

    if idem:
        existing = GiveawayEntry.objects.filter(idempotency_key=idem).select_related("giveaway").first()
        if existing:
            if existing.user_id != user.id or existing.giveaway_id != giveaway.id:
                raise ClientError("IDEMPOTENCY_CONFLICT", "Idempotency key already used", 409)
            return _idempotent_response(existing)

    with transaction.atomic():
        gw = Giveaway.objects.select_for_update().get(pk=giveaway.pk)
        if gw.status != Giveaway.STATUS_ACTIVE or gw.ends_at <= timezone.now():
            raise ClientError("GIVEAWAY_ENDED", "Giveaway has ended", 400)

        bal = (
            GiveawayTicketBalance.objects.select_for_update()
            .filter(user_id=user.id)
            .first()
        )
        if bal is None:
            bal = GiveawayTicketBalance.objects.create(user=user)
        available = int(bal.available or 0)
        if available < tickets:
            raise ClientError("INSUFFICIENT_TICKETS", "Not enough tickets", 400)

        bal.available = available - tickets
        bal.save(update_fields=["available", "updated_at"])

        part, created = GiveawayParticipation.objects.select_for_update().get_or_create(
            giveaway=gw,
            user=user,
            defaults={"tickets_total": 0},
        )
        part.tickets_total = int(part.tickets_total or 0) + tickets
        part.save(update_fields=["tickets_total", "last_entered_at"])

        try:
            GiveawayEntry.objects.create(
                giveaway=gw,
                user=user,
                tickets=tickets,
                idempotency_key=idem,
            )
        except IntegrityError as exc:
            if idem:
                existing = GiveawayEntry.objects.filter(idempotency_key=idem).first()
                if existing and existing.user_id == user.id and existing.giveaway_id == gw.id:
                    return _idempotent_response(existing)
                if existing:
                    raise ClientError(
                        "IDEMPOTENCY_CONFLICT",
                        "Idempotency key already used",
                        409,
                    ) from exc
            raise

        if created:
            Giveaway.objects.filter(pk=gw.pk).update(
                participant_count=F("participant_count") + 1,
                ticket_pool_total=F("ticket_pool_total") + tickets,
            )
        else:
            Giveaway.objects.filter(pk=gw.pk).update(
                ticket_pool_total=F("ticket_pool_total") + tickets,
            )

        gw.refresh_from_db(fields=["ticket_pool_total"])

    def _publish() -> None:
        publish_user_event(
            int(user.id),
            GIVEAWAY_TICKETS_SPENT,
            data={
                "giveaway_id": str(giveaway.id),
                "tickets": tickets,
                "available": int(bal.available or 0),
            },
        )

    transaction.on_commit(_publish)

    part.refresh_from_db(fields=["tickets_total"])
    return {
        "ok": True,
        "available": int(bal.available or 0),
        "tickets_in_pool": int(gw.ticket_pool_total or 0),
        "your_tickets": int(part.tickets_total or 0),
        "idempotent": False,
    }


def pick_random_ticket_from_pool(
    pool: list[tuple[int, int]],
    *,
    rng: secrets.SystemRandom | None = None,
) -> int | None:
    """Pick one ticket uniformly from the shared pool; consumed ticket is removed for the next spin."""
    if not pool:
        return None
    rng = rng or secrets.SystemRandom()
    total = sum(int(count) for _, count in pool)
    if total <= 0:
        return None
    ticket_index = rng.randrange(total)
    running = 0
    for idx, (user_id, count) in enumerate(pool):
        running += int(count)
        if ticket_index < running:
            remaining = int(count) - 1
            if remaining <= 0:
                pool.pop(idx)
            else:
                pool[idx] = (int(user_id), remaining)
            return int(user_id)
    return None


def _credit_giveaway_prize(winner: GiveawayWinner, *, locale: str = "en") -> UserGift | None:
    if winner.user_gift_id:
        return UserGift.objects.filter(pk=winner.user_gift_id).first()
    gift = winner.giveaway_prize.telegram_gift
    user_gift = UserGift.objects.create(
        user=winner.user,
        telegram_gift=gift,
        source=UserGift.SOURCE_GIVEAWAY,
        status=UserGift.STATUS_IN_INVENTORY,
        metadata={
            "giveaway_id": str(winner.giveaway_id),
            "prize_id": str(winner.giveaway_prize_id),
            "place": winner.place,
        },
    )
    winner.user_gift = user_gift
    winner.save(update_fields=["user_gift"])
    try:
        from .inventory_tracking import record_gift_credited

        loc = (getattr(winner.user, "locale", None) or locale or "en").lower()[:2]
        record_gift_credited(
            user_gift=user_gift,
            locale=loc,
            source=UserGift.SOURCE_GIVEAWAY,
            giveaway_id=str(winner.giveaway_id),
            place=winner.place,
        )
    except Exception:  # noqa: BLE001
        logger.exception("giveaway_gift_event_failed winner=%s", winner.pk)
    return user_gift


def cancel_giveaway(giveaway_id: str) -> dict[str, Any]:
    """Refund entry tickets and mark an active giveaway cancelled."""
    now = timezone.now()
    refunds: list[tuple[int, int, int]] = []

    with transaction.atomic():
        try:
            gw = Giveaway.objects.select_for_update().get(pk=giveaway_id)
        except (Giveaway.DoesNotExist, ValidationError, ValueError, TypeError):
            return {"ok": False, "reason": "not_found"}

        if gw.status == Giveaway.STATUS_CANCELLED:
            return {"ok": True, "skipped": True, "reason": "already_cancelled"}

        if gw.status == Giveaway.STATUS_COMPLETED or gw.drawn_at is not None:
            return {"ok": False, "reason": "already_drawn"}

        if gw.status != Giveaway.STATUS_ACTIVE:
            return {"ok": False, "reason": "not_active"}

        refund_rows = list(
            GiveawayEntry.objects.filter(giveaway=gw)
            .values("user_id")
            .annotate(total=Sum("tickets"))
            .order_by("user_id")
        )
        totals_by_user = {
            int(row["user_id"]): int(row["total"] or 0)
            for row in refund_rows
            if int(row["total"] or 0) > 0
        }
        user_ids = sorted(totals_by_user)
        balances: dict[int, GiveawayTicketBalance] = {}
        if user_ids:
            balances = {
                int(bal.user_id): bal
                for bal in GiveawayTicketBalance.objects.select_for_update()
                .filter(user_id__in=user_ids)
                .order_by("user_id")
            }
            missing_ids = [uid for uid in user_ids if uid not in balances]
            if missing_ids:
                GiveawayTicketBalance.objects.bulk_create(
                    [
                        GiveawayTicketBalance(user_id=uid, available=0)
                        for uid in missing_ids
                    ],
                    ignore_conflicts=True,
                )
                balances = {
                    int(bal.user_id): bal
                    for bal in GiveawayTicketBalance.objects.select_for_update()
                    .filter(user_id__in=user_ids)
                    .order_by("user_id")
                }
            refund_at = timezone.now()
            to_update: list[GiveawayTicketBalance] = []
            for uid in user_ids:
                bal = balances[uid]
                total = totals_by_user[uid]
                bal.available = int(bal.available or 0) + total
                bal.updated_at = refund_at
                to_update.append(bal)
                refunds.append((uid, total, int(bal.available or 0)))
            GiveawayTicketBalance.objects.bulk_update(to_update, ["available", "updated_at"])

        GiveawayParticipation.objects.filter(giveaway=gw).update(tickets_total=0)
        gw.ticket_pool_total = 0
        _snapshot_giveaway_prizes(gw)
        gw.status = Giveaway.STATUS_CANCELLED
        gw.completed_at = now
        gw.save(update_fields=["ticket_pool_total", "status", "completed_at", "updated_at"])

    def _publish() -> None:
        payload_base = {"giveaway_id": str(gw.id)}
        for uid, tickets, available in refunds:
            publish_user_event(
                uid,
                GIVEAWAY_CANCELLED,
                data={
                    **payload_base,
                    "tickets": tickets,
                    "available": available,
                },
            )

    if refunds:
        transaction.on_commit(_publish)

    logger.info("giveaway_cancelled id=%s refunds=%s", giveaway_id, len(refunds))
    return {"ok": True, "refunded_users": len(refunds)}


def draw_giveaway(giveaway_id: str, *, force: bool = False) -> dict[str, Any]:
    """One random ticket spin per prize from the shared pool; each ticket wins at most once."""
    now = timezone.now()
    notify_ids: set[int] = set()
    inventory_notify: list[tuple[int, str]] = []
    winners_created = 0
    pool_size = 0
    result: dict[str, Any] = {"ok": True, "winners": 0}

    with transaction.atomic():
        try:
            gw = Giveaway.objects.select_for_update().get(pk=giveaway_id)
        except Giveaway.DoesNotExist:
            return {"ok": False, "reason": "not_found"}

        if gw.drawn_at is not None:
            return {"ok": True, "skipped": True, "reason": "already_drawn"}

        if gw.status == Giveaway.STATUS_CANCELLED:
            return {"ok": True, "skipped": True, "reason": "cancelled"}

        if gw.status != Giveaway.STATUS_ACTIVE:
            return {"ok": False, "reason": "not_active"}

        if not force and gw.ends_at > now:
            return {"ok": False, "reason": "not_due"}

        prizes = list(
            GiveawayPrize.objects.filter(giveaway=gw)
            .select_related("telegram_gift")
            .order_by("sort_order", "created_at")
        )
        _snapshot_giveaway_prizes(gw)

        def _finalize_draw() -> None:
            gw.status = Giveaway.STATUS_COMPLETED
            gw.drawn_at = now
            gw.completed_at = now
            gw.save(update_fields=["status", "drawn_at", "completed_at", "updated_at"])
            _burn_giveaway_pool_tickets(gw)

        if not prizes:
            _finalize_draw()
            result["reason"] = "no_prizes"
        else:
            parts = list(
                GiveawayParticipation.objects.filter(giveaway=gw, tickets_total__gt=0)
                .select_related("user")
                .order_by("first_entered_at")
            )
            pool: list[tuple[int, int]] = [
                (int(p.user_id), int(p.tickets_total)) for p in parts if int(p.tickets_total) > 0
            ]
            pool_size = sum(count for _, count in pool)
            rng = secrets.SystemRandom()
            notify_ids = {int(p.user_id) for p in parts}

            for place, prize in enumerate(prizes, start=1):
                # No tickets left → stop spins; remaining prizes stay unassigned, then finalize.
                if not pool:
                    break
                winner_uid = pick_random_ticket_from_pool(pool, rng=rng)
                if winner_uid is None:
                    continue
                user = next(p.user for p in parts if int(p.user_id) == winner_uid)
                winner = GiveawayWinner.objects.create(
                    giveaway=gw,
                    user=user,
                    giveaway_prize=prize,
                    place=place,
                )
                winners_created += 1
                credited = _credit_giveaway_prize(winner)
                if credited is not None:
                    inventory_notify.append((int(winner.user_id), str(credited.id)))

            _finalize_draw()
            result["winners"] = winners_created

    def _broadcast() -> None:
        for uid, user_gift_id in inventory_notify:
            try:
                publish_user_event(
                    uid,
                    INVENTORY_CHANGED,
                    data={
                        "user_gift_id": user_gift_id,
                        "status": UserGift.STATUS_IN_INVENTORY,
                        "source": UserGift.SOURCE_GIVEAWAY,
                    },
                )
            except Exception:  # noqa: BLE001
                logger.exception(
                    "giveaway_inventory_event_failed user=%s gift=%s",
                    uid,
                    user_gift_id,
                )
        payload = {"giveaway_id": str(giveaway_id)}
        for uid in notify_ids:
            publish_user_event(uid, GIVEAWAY_COMPLETED, data=payload)

    transaction.on_commit(_broadcast)
    logger.info(
        "giveaway_drawn id=%s winners=%s pool=%s",
        giveaway_id,
        winners_created,
        pool_size,
    )
    return result


def draw_due_giveaways() -> dict[str, Any]:
    from .giveaway_draw_schedule import schedule_giveaway_draw_eta

    now = timezone.now()
    for gw in Giveaway.objects.filter(
        status=Giveaway.STATUS_ACTIVE,
        drawn_at__isnull=True,
        ends_at__gt=now,
    ).only("id", "status", "ends_at", "drawn_at")[:100]:
        schedule_giveaway_draw_eta(gw)

    ids = list(
        Giveaway.objects.filter(
            status=Giveaway.STATUS_ACTIVE,
            drawn_at__isnull=True,
            ends_at__lte=now,
        ).values_list("id", flat=True)
    )
    results = []
    for gid in ids:
        results.append(draw_giveaway(str(gid)))
    return {"ok": True, "count": len(ids), "results": results}