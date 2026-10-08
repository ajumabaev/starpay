"""Telegram broadcast campaign engine: audience, runs, scheduling, delivery."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import Any

from django.core.cache import cache
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, QuerySet, Subquery
from django.db.models.functions import Greatest
from django.utils import timezone

from .broadcast_send import is_bot_block_error, send_broadcast_message
from .locks import try_named_lock
from .models import (
    BroadcastCampaign,
    BroadcastCampaignMessage,
    BroadcastDelivery,
    BroadcastMessage,
    BroadcastRun,
    User,
)
from .services import get_or_create_app_config

logger = logging.getLogger(__name__)

# Global gap between any two broadcasts to the same user (anti-flood across campaigns).
USER_COOLDOWN_SECONDS = 90
USER_COOLDOWN_KEY = "starpay:bcast:cooldown:{user_id}"

# Conservative global rate for private-chat mass sends (Telegram ~30/s theoretical;
# stay well below to reduce flood / account restrictions).
RATE_KEY = "starpay:bcast:rate"
RATE_LIMIT_PER_SEC = 8

# Extra pacing for large audiences.
BATCH_PAUSE_EVERY = 25
BATCH_PAUSE_SECONDS = 2.5
INTER_SEND_SLEEP = 0.08

DELIVERY_CHUNK = 40


def interval_timedelta(unit: str, value: int) -> timedelta:
    n = max(int(value or 0), 0)
    u = (unit or BroadcastCampaign.UNIT_DAYS).strip().lower()
    if u == BroadcastCampaign.UNIT_MINUTES:
        return timedelta(minutes=n)
    if u == BroadcastCampaign.UNIT_HOURS:
        return timedelta(hours=n)
    if u == BroadcastCampaign.UNIT_WEEKS:
        return timedelta(weeks=n)
    if u == BroadcastCampaign.UNIT_MONTHS:
        return timedelta(days=30 * n)
    return timedelta(days=n)


def resolve_audience(campaign: BroadcastCampaign) -> QuerySet[User]:
    """Resolve recipients.

    Filters stack:
    1. Must have telegram_id
    2. audience_mode: all | selected | single
    3. inactive_only — no recent bot AND no recent website activity
       (last_bot_interaction_at / last_miniapp_at / last_login / AnalyticsEvent sessions)
    4. once_per_inactivity — while still idle, re-notify only after another full
       inactive window since the last successful send (or sooner if they came back
       and went idle again)
    """
    from .models import AnalyticsEvent

    qs = User.objects.filter(telegram_id__isnull=False).exclude(telegram_id=0)
    if campaign.audience_mode != BroadcastCampaign.AUDIENCE_SINGLE:
        qs = qs.exclude(bot_blocked=True)
    if campaign.audience_mode in (
        BroadcastCampaign.AUDIENCE_SELECTED,
        BroadcastCampaign.AUDIENCE_SINGLE,
    ):
        qs = qs.filter(pk__in=campaign.audience_users.values_list("pk", flat=True))

    if campaign.inactive_only:
        # Active = at least one touch with bot OR website within the window.
        # Inactive = none of those (or never interacted).
        threshold = timezone.now() - interval_timedelta(
            campaign.inactive_unit,
            campaign.inactive_value,
        )
        recent_site_events = AnalyticsEvent.objects.filter(
            user_id=OuterRef("pk"),
            created_at__gte=threshold,
        ).exclude(event_type="page_leave")
        qs = qs.exclude(
            Q(last_bot_interaction_at__gte=threshold)
            | Q(last_miniapp_at__gte=threshold)
            | Q(last_login__gte=threshold)
            | Exists(recent_site_events)
        )

        if campaign.once_per_inactivity:
            last_sent_sq = (
                BroadcastDelivery.objects.filter(
                    campaign_id=campaign.pk,
                    user_id=OuterRef("pk"),
                    status=BroadcastDelivery.STATUS_SENT,
                )
                .order_by("-sent_at", "-id")
                .values("sent_at")[:1]
            )
            qs = qs.annotate(
                _bcast_last_sent=Subquery(last_sent_sq),
                _bcast_last_activity=Greatest(
                    "last_bot_interaction_at",
                    "last_miniapp_at",
                    "last_login",
                ),
            ).filter(
                # Never sent, OR last send older than inactive window (still idle → remind),
                # OR user interacted after last send (streak reset; inactive filter already applied).
                Q(_bcast_last_sent__isnull=True)
                | Q(_bcast_last_sent__lt=threshold)
                | Q(
                    _bcast_last_activity__isnull=False,
                    _bcast_last_activity__gt=F("_bcast_last_sent"),
                )
            )
    return qs.order_by("id")


def campaign_messages_ordered(campaign: BroadcastCampaign) -> list[BroadcastMessage]:
    links = (
        BroadcastCampaignMessage.objects.filter(campaign=campaign, message__is_active=True)
        .select_related("message")
        .order_by("position", "id")
    )
    return [link.message for link in links]


def campaign_is_due(campaign: BroadcastCampaign, *, now: datetime | None = None) -> bool:
    if not campaign.is_active:
        return False
    now = now or timezone.now()
    if campaign.schedule_mode == BroadcastCampaign.SCHEDULE_ONCE:
        if campaign.once_completed_at is not None:
            return False
        if campaign.next_run_at is None:
            return True
        return campaign.next_run_at <= now
    # cyclic
    if campaign.next_run_at is None:
        return True
    return campaign.next_run_at <= now


def _mark_user_bot_blocked(user: User, *, blocked: bool) -> None:
    now = timezone.now()
    if blocked:
        if not user.bot_blocked:
            User.objects.filter(pk=user.pk).update(bot_blocked=True, bot_blocked_at=now)
            user.bot_blocked = True
            user.bot_blocked_at = now
    else:
        if user.bot_blocked:
            User.objects.filter(pk=user.pk).update(bot_blocked=False, bot_blocked_at=None)
            user.bot_blocked = False
            user.bot_blocked_at = None


def _user_on_cooldown(user_id: int) -> bool:
    return bool(cache.get(USER_COOLDOWN_KEY.format(user_id=user_id)))


def _set_user_cooldown(user_id: int) -> None:
    cache.set(
        USER_COOLDOWN_KEY.format(user_id=user_id),
        "1",
        timeout=USER_COOLDOWN_SECONDS,
    )


def _wait_user_cooldown(user_id: int) -> None:
    """Block until per-user cooldown expires (do not drop once-run deliveries)."""
    if not _user_on_cooldown(user_id):
        return
    for _ in range(USER_COOLDOWN_SECONDS + 5):
        if not _user_on_cooldown(user_id):
            return
        time.sleep(1)


def _acquire_rate_slot() -> None:
    """Block until under RATE_LIMIT_PER_SEC for the current second window."""
    for _ in range(40):
        key = f"{RATE_KEY}:{int(time.time())}"
        try:
            n = cache.incr(key)
        except ValueError:
            cache.add(key, 0, timeout=2)
            try:
                n = cache.incr(key)
            except ValueError:
                n = 1
        if n <= RATE_LIMIT_PER_SEC:
            return
        time.sleep(0.05)
    time.sleep(0.2)


def finish_run_schedule(campaign: BroadcastCampaign, *, now: datetime | None = None) -> None:
    now = now or timezone.now()
    fields = ["last_run_at", "updated_at"]
    campaign.last_run_at = now
    if campaign.schedule_mode == BroadcastCampaign.SCHEDULE_ONCE:
        # One-shot: mark done and hard-disable so it cannot fire again until re-enabled.
        campaign.once_completed_at = now
        campaign.next_run_at = None
        campaign.is_active = False
        fields.extend(["once_completed_at", "next_run_at", "is_active"])
    else:
        campaign.next_run_at = now + interval_timedelta(
            campaign.interval_unit,
            campaign.interval_value,
        )
        fields.append("next_run_at")
    campaign.save(update_fields=fields)


def start_campaign_run(
    campaign_id: int,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Create a run + queued deliveries under a campaign lock. Enqueues process task.

    ``is_active`` is always required (hard gate). ``force`` only bypasses schedule
    due checks (e.g. admin "Run now" on an already-active campaign).
    """
    with try_named_lock(f"broadcast:campaign:{campaign_id}", ttl_seconds=120) as owned:
        if not owned:
            return {"ok": False, "skipped": True, "reason": "lock"}

        campaign = BroadcastCampaign.objects.filter(pk=campaign_id).first()
        if campaign is None:
            return {"ok": False, "reason": "not_found"}
        if not campaign.is_active:
            return {"ok": False, "skipped": True, "reason": "inactive"}
        if not force and not campaign_is_due(campaign):
            return {"ok": False, "skipped": True, "reason": "not_due"}

        if BroadcastRun.objects.filter(
            campaign_id=campaign_id,
            status__in=[BroadcastRun.STATUS_PENDING, BroadcastRun.STATUS_RUNNING],
        ).exists():
            return {"ok": False, "skipped": True, "reason": "already_running"}

        messages = campaign_messages_ordered(campaign)
        if not messages:
            return {"ok": False, "reason": "no_messages"}

        users = list(resolve_audience(campaign).only("id", "telegram_id"))
        now = timezone.now()
        logger.info(
            "broadcast_run_enqueue campaign=%s mode=%s inactive_only=%s targeted=%s messages=%s",
            campaign_id,
            campaign.audience_mode,
            campaign.inactive_only,
            len(users),
            len(messages),
        )
        with transaction.atomic():
            run = BroadcastRun.objects.create(
                campaign=campaign,
                status=BroadcastRun.STATUS_PENDING,
                targeted_count=len(users),
            )
            bulk: list[BroadcastDelivery] = []
            for user in users:
                for msg in messages:
                    bulk.append(
                        BroadcastDelivery(
                            run=run,
                            campaign=campaign,
                            user_id=user.pk,
                            message=msg,
                            status=BroadcastDelivery.STATUS_QUEUED,
                        )
                    )
            if bulk:
                BroadcastDelivery.objects.bulk_create(bulk, batch_size=500)

            # Reserve schedule immediately so tick does not double-start.
            if campaign.schedule_mode == BroadcastCampaign.SCHEDULE_ONCE:
                campaign.next_run_at = None
                campaign.save(update_fields=["next_run_at", "updated_at"])
            else:
                # Tentative next; finish_run_schedule will set final from completion time.
                campaign.next_run_at = now + interval_timedelta(
                    campaign.interval_unit,
                    max(campaign.interval_value, 1),
                )
                campaign.save(update_fields=["next_run_at", "updated_at"])

        from .tasks import process_broadcast_run

        process_broadcast_run.apply_async(args=[run.pk], queue="broadcasts")
        return {"ok": True, "run_id": run.pk, "targeted": len(users), "messages": len(messages)}


def tick_due_campaigns() -> dict[str, Any]:
    now = timezone.now()
    due_ids = list(
        BroadcastCampaign.objects.filter(is_active=True)
        .filter(Q(next_run_at__isnull=True) | Q(next_run_at__lte=now))
        .exclude(
            schedule_mode=BroadcastCampaign.SCHEDULE_ONCE,
            once_completed_at__isnull=False,
        )
        .order_by("id")
        .values_list("id", flat=True)[:50]
    )
    started: list[int] = []
    skipped = 0
    for cid in due_ids:
        result = start_campaign_run(cid)
        if result.get("ok"):
            started.append(int(result["run_id"]))
        else:
            skipped += 1
    return {"due": len(due_ids), "started": len(started), "run_ids": started, "skipped": skipped}


def process_run(run_id: int) -> dict[str, Any]:
    run = (
        BroadcastRun.objects.select_related("campaign")
        .filter(pk=run_id)
        .first()
    )
    if run is None:
        return {"ok": False, "reason": "not_found"}
    if run.status in (
        BroadcastRun.STATUS_COMPLETED,
        BroadcastRun.STATUS_FAILED,
        BroadcastRun.STATUS_CANCELLED,
    ):
        return {"ok": True, "skipped": True, "reason": "terminal", "status": run.status}

    campaign = run.campaign
    with try_named_lock(f"broadcast:run:{run_id}", ttl_seconds=3600) as owned:
        if not owned:
            return {"ok": False, "skipped": True, "reason": "lock"}

        run.refresh_from_db()
        campaign.refresh_from_db(fields=["is_active"])
        # Hard gate: never send while campaign is off (even if a run was already queued).
        if not campaign.is_active:
            remaining = BroadcastDelivery.objects.filter(
                run=run,
                status=BroadcastDelivery.STATUS_QUEUED,
            )
            skipped_n = remaining.update(
                status=BroadcastDelivery.STATUS_SKIPPED,
                error_code="campaign_disabled",
                error_detail="campaign inactive — send blocked",
            )
            run.status = BroadcastRun.STATUS_CANCELLED
            run.started_at = run.started_at or timezone.now()
            run.finished_at = timezone.now()
            run.skipped_count = (run.skipped_count or 0) + skipped_n
            run.error_detail = "campaign_inactive"
            run.save(
                update_fields=[
                    "status",
                    "started_at",
                    "finished_at",
                    "skipped_count",
                    "error_detail",
                ]
            )
            return {
                "ok": False,
                "skipped": True,
                "reason": "inactive",
                "status": run.status,
                "skipped_count": skipped_n,
            }

        if run.status == BroadcastRun.STATUS_PENDING:
            run.status = BroadcastRun.STATUS_RUNNING
            run.started_at = timezone.now()
            run.save(update_fields=["status", "started_at"])

        cfg = get_or_create_app_config()
        token = (cfg.bot_token or "").strip()
        if not token:
            run.status = BroadcastRun.STATUS_FAILED
            run.finished_at = timezone.now()
            run.error_detail = "no_bot_token"
            run.save(update_fields=["status", "finished_at", "error_detail"])
            return {"ok": False, "reason": "no_bot_token"}

        gap = max(int(campaign.min_gap_seconds or 0), 1)
        sent = failed = skipped = 0
        last_user_id: int | None = None
        sends_since_pause = 0
        blocked_user_ids: set[int] = set()

        while True:
            campaign.refresh_from_db(fields=["is_active"])
            if not campaign.is_active and run.status == BroadcastRun.STATUS_RUNNING:
                # Hard stop at chunk boundary when admin disables mid-run.
                remaining = BroadcastDelivery.objects.filter(
                    run=run,
                    status=BroadcastDelivery.STATUS_QUEUED,
                )
                cancelled_n = remaining.update(
                    status=BroadcastDelivery.STATUS_SKIPPED,
                    error_code="campaign_disabled",
                    error_detail="campaign disabled during run",
                )
                skipped += cancelled_n
                run.status = BroadcastRun.STATUS_CANCELLED
                run.finished_at = timezone.now()
                run.sent_count = (run.sent_count or 0) + sent
                run.failed_count = (run.failed_count or 0) + failed
                run.skipped_count = (run.skipped_count or 0) + skipped
                run.save(
                    update_fields=[
                        "status",
                        "finished_at",
                        "sent_count",
                        "failed_count",
                        "skipped_count",
                    ]
                )
                return {
                    "ok": True,
                    "status": run.status,
                    "sent": sent,
                    "failed": failed,
                    "skipped": skipped,
                }

            chunk = list(
                BroadcastDelivery.objects.filter(
                    run=run,
                    status=BroadcastDelivery.STATUS_QUEUED,
                )
                .select_related("user", "message")
                .prefetch_related("message__buttons")
                .order_by("id")[:DELIVERY_CHUNK]
            )
            if not chunk:
                break

            for delivery in chunk:
                user = delivery.user
                msg = delivery.message

                if user.pk in blocked_user_ids:
                    continue

                if not user.telegram_id:
                    delivery.status = BroadcastDelivery.STATUS_SKIPPED
                    delivery.error_code = "no_telegram_id"
                    delivery.save(update_fields=["status", "error_code"])
                    skipped += 1
                    continue

                if last_user_id != user.pk:
                    _wait_user_cooldown(user.pk)

                if last_user_id == user.pk and gap > 0:
                    time.sleep(gap)
                last_user_id = user.pk

                _acquire_rate_slot()
                if INTER_SEND_SLEEP > 0:
                    time.sleep(INTER_SEND_SLEEP)
                try:
                    send_broadcast_message(
                        token=token,
                        chat_id=int(user.telegram_id),
                        message=msg,
                        locale=user.locale or "en",
                    )
                except Exception as exc:  # noqa: BLE001
                    detail = str(exc)[:255]
                    delivery.status = BroadcastDelivery.STATUS_FAILED
                    delivery.error_code = "send_failed"
                    delivery.error_detail = detail
                    delivery.save(update_fields=["status", "error_code", "error_detail"])
                    failed += 1
                    if is_bot_block_error(exc):
                        _mark_user_bot_blocked(user, blocked=True)
                        blocked_user_ids.add(user.pk)
                        skipped += BroadcastDelivery.objects.filter(
                            run=run,
                            user_id=user.pk,
                            status=BroadcastDelivery.STATUS_QUEUED,
                        ).update(
                            status=BroadcastDelivery.STATUS_SKIPPED,
                            error_code="bot_blocked",
                        )
                    logger.warning(
                        "broadcast_send_failed run=%s user=%s err=%s",
                        run_id,
                        user.pk,
                        detail[:120],
                    )
                    continue

                now = timezone.now()
                delivery.status = BroadcastDelivery.STATUS_SENT
                delivery.sent_at = now
                delivery.error_code = ""
                delivery.error_detail = ""
                delivery.save(update_fields=["status", "sent_at", "error_code", "error_detail"])
                _mark_user_bot_blocked(user, blocked=False)
                _set_user_cooldown(user.pk)
                sent += 1
                sends_since_pause += 1
                if sends_since_pause >= BATCH_PAUSE_EVERY:
                    time.sleep(BATCH_PAUSE_SECONDS)
                    sends_since_pause = 0

        run.refresh_from_db()
        run.status = BroadcastRun.STATUS_COMPLETED
        run.finished_at = timezone.now()
        run.sent_count = (run.sent_count or 0) + sent
        run.failed_count = (run.failed_count or 0) + failed
        run.skipped_count = (run.skipped_count or 0) + skipped
        run.save(
            update_fields=[
                "status",
                "finished_at",
                "sent_count",
                "failed_count",
                "skipped_count",
            ]
        )
        finish_run_schedule(campaign)
        return {
            "ok": True,
            "status": run.status,
            "sent": sent,
            "failed": failed,
            "skipped": skipped,
        }


def retry_delivery(delivery_id: int) -> dict[str, Any]:
    """Manually re-send one delivery (single attempt). Updates ledger + run counters."""
    delivery = (
        BroadcastDelivery.objects.select_related("user", "message", "run", "campaign")
        .filter(pk=delivery_id)
        .first()
    )
    if delivery is None:
        return {"ok": False, "reason": "not_found"}

    user = delivery.user
    msg = delivery.message
    if not user.telegram_id:
        delivery.status = BroadcastDelivery.STATUS_SKIPPED
        delivery.error_code = "no_telegram_id"
        delivery.error_detail = "user has no telegram_id"
        delivery.save(update_fields=["status", "error_code", "error_detail"])
        return {"ok": False, "reason": "no_telegram_id"}

    cfg = get_or_create_app_config()
    token = (cfg.bot_token or "").strip()
    if not token:
        return {"ok": False, "reason": "no_bot_token"}

    prev_status = delivery.status
    _acquire_rate_slot()
    if INTER_SEND_SLEEP > 0:
        time.sleep(INTER_SEND_SLEEP)

    try:
        send_broadcast_message(
            token=token,
            chat_id=int(user.telegram_id),
            message=msg,
            locale=user.locale or "en",
        )
    except Exception as exc:  # noqa: BLE001
        detail = str(exc)[:255]
        delivery.status = BroadcastDelivery.STATUS_FAILED
        delivery.error_code = "send_failed"
        delivery.error_detail = detail
        delivery.sent_at = None
        delivery.save(update_fields=["status", "error_code", "error_detail", "sent_at"])
        if is_bot_block_error(exc):
            _mark_user_bot_blocked(user, blocked=True)
        run = delivery.run
        run.refresh_from_db()
        if prev_status == BroadcastDelivery.STATUS_SENT:
            run.sent_count = max(int(run.sent_count or 0) - 1, 0)
            run.failed_count = int(run.failed_count or 0) + 1
            run.save(update_fields=["sent_count", "failed_count"])
        elif prev_status == BroadcastDelivery.STATUS_SKIPPED:
            run.skipped_count = max(int(run.skipped_count or 0) - 1, 0)
            run.failed_count = int(run.failed_count or 0) + 1
            run.save(update_fields=["skipped_count", "failed_count"])
        elif prev_status == BroadcastDelivery.STATUS_QUEUED:
            run.failed_count = int(run.failed_count or 0) + 1
            run.save(update_fields=["failed_count"])
        logger.warning("broadcast_retry_failed delivery=%s err=%s", delivery_id, detail[:120])
        return {"ok": False, "reason": "send_failed", "error": detail[:200]}

    now = timezone.now()
    delivery.status = BroadcastDelivery.STATUS_SENT
    delivery.sent_at = now
    delivery.error_code = ""
    delivery.error_detail = ""
    delivery.save(update_fields=["status", "sent_at", "error_code", "error_detail"])
    _mark_user_bot_blocked(user, blocked=False)
    _set_user_cooldown(user.pk)

    run = delivery.run
    run.refresh_from_db()
    if prev_status == BroadcastDelivery.STATUS_FAILED:
        run.failed_count = max(int(run.failed_count or 0) - 1, 0)
        run.sent_count = int(run.sent_count or 0) + 1
        run.save(update_fields=["failed_count", "sent_count"])
    elif prev_status == BroadcastDelivery.STATUS_SKIPPED:
        run.skipped_count = max(int(run.skipped_count or 0) - 1, 0)
        run.sent_count = int(run.sent_count or 0) + 1
        run.save(update_fields=["skipped_count", "sent_count"])
    elif prev_status == BroadcastDelivery.STATUS_QUEUED:
        run.sent_count = int(run.sent_count or 0) + 1
        run.save(update_fields=["sent_count"])

    logger.info("broadcast_retry_ok delivery=%s user=%s", delivery_id, user.pk)
    return {"ok": True, "delivery_id": delivery_id, "sent": True}


def enqueue_retry_deliveries(delivery_ids: list[int]) -> dict[str, Any]:
    ids = [int(x) for x in delivery_ids if x]
    if not ids:
        return {"ok": False, "reason": "empty"}
    from .tasks import retry_broadcast_deliveries_task

    retry_broadcast_deliveries_task.apply_async(args=[ids], queue="broadcasts")
    return {"ok": True, "queued": len(ids)}


def retry_failed_in_run(run_id: int) -> dict[str, Any]:
    ids = list(
        BroadcastDelivery.objects.filter(
            run_id=run_id,
            status=BroadcastDelivery.STATUS_FAILED,
        ).values_list("id", flat=True)[:5000]
    )
    if not ids:
        return {"ok": False, "reason": "no_failed"}
    return enqueue_retry_deliveries(ids)
