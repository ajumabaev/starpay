"""Daily / one-time task progress and claimable rewards."""

from __future__ import annotations

import logging
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.utils import timezone

from .exceptions import ClientError
from .models import (
    BuyOrder,
    ClaimableReward,
    TaskDefinition,
    User,
    UserTaskProgress,
)
from .rewards import create_claimable_reward

logger = logging.getLogger(__name__)


def period_key_for(definition: TaskDefinition) -> str:
    if definition.cadence == TaskDefinition.CADENCE_DAILY:
        return timezone.now().strftime("%Y-%m-%d")
    return ""


def _metric_value(*, user: User, definition: TaskDefinition, period_key: str) -> int:
    if definition.metric == TaskDefinition.METRIC_INVITE_COUNT:
        return User.objects.filter(referred_by_id=user.id).count()
    if definition.metric == TaskDefinition.METRIC_BUY_COUNT:
        qs = BuyOrder.objects.filter(
            user_id=user.id,
            status=BuyOrder.STATUS_COMPLETED,
            dry_run=False,
        )
        if definition.cadence == TaskDefinition.CADENCE_DAILY and period_key:
            from datetime import datetime, timezone as dt_tz

            day_start = datetime.strptime(period_key, "%Y-%m-%d").replace(tzinfo=dt_tz.utc)
            day_end = day_start + timedelta(days=1)
            qs = qs.filter(completed_at__gte=day_start, completed_at__lt=day_end)
        return qs.count()
    if definition.metric in {
        TaskDefinition.METRIC_BOT_OPEN,
        TaskDefinition.METRIC_CHANNEL_JOIN,
    }:
        row = UserTaskProgress.objects.filter(
            user=user, definition=definition, period_key=period_key
        ).first()
        return int(row.progress) if row else 0
    return 0


@transaction.atomic
def sync_task_progress(*, user: User, definition: TaskDefinition | None = None) -> list[UserTaskProgress]:
    """Recompute progress from DB metrics; complete + create claimable when target met."""
    defs = TaskDefinition.objects.filter(is_enabled=True)
    if definition is not None:
        defs = defs.filter(id=definition.id)
    updated: list[UserTaskProgress] = []
    for d in defs:
        pk = period_key_for(d)
        value = _metric_value(user=user, definition=d, period_key=pk)
        row, _ = UserTaskProgress.objects.select_for_update().get_or_create(
            user=user,
            definition=d,
            period_key=pk,
            defaults={"progress": 0, "status": UserTaskProgress.STATUS_ACTIVE},
        )
        if row.status in {UserTaskProgress.STATUS_CLAIMED, UserTaskProgress.STATUS_COMPLETED}:
            # Still ensure claimable exists for completed-but-unclaimed.
            if row.status == UserTaskProgress.STATUS_COMPLETED and Decimal(d.reward_amount) > 0:
                create_claimable_reward(
                    user=user,
                    amount=Decimal(d.reward_amount),
                    source_type=ClaimableReward.SOURCE_TASK,
                    idempotency_key=f"claimable:task:{row.id}",
                    source_id=str(row.id),
                    title=d.title or d.code,
                    asset_symbol=d.reward_asset or "STARS",
                    metadata={"task_code": d.code, "period_key": pk},
                )
            updated.append(row)
            continue

        row.progress = int(value)
        target = max(1, int(d.target_count or 1))
        fields = ["progress", "updated_at"]
        if row.progress >= target:
            row.progress = max(row.progress, target)
            row.status = UserTaskProgress.STATUS_COMPLETED
            row.completed_at = timezone.now()
            fields.extend(["status", "completed_at"])
            row.save(update_fields=fields)
            if Decimal(d.reward_amount) > 0:
                create_claimable_reward(
                    user=user,
                    amount=Decimal(d.reward_amount),
                    source_type=ClaimableReward.SOURCE_TASK,
                    idempotency_key=f"claimable:task:{row.id}",
                    source_id=str(row.id),
                    title=d.title or d.code,
                    asset_symbol=d.reward_asset or "STARS",
                    metadata={"task_code": d.code, "period_key": pk},
                )
        else:
            row.save(update_fields=fields)
        updated.append(row)
    return updated


def on_referral_attached(referrer: User) -> None:
    for d in TaskDefinition.objects.filter(
        is_enabled=True,
        metric=TaskDefinition.METRIC_INVITE_COUNT,
        cadence=TaskDefinition.CADENCE_ONCE,
    ):
        sync_task_progress(user=referrer, definition=d)


def on_buy_completed(user: User) -> None:
    for d in TaskDefinition.objects.filter(
        is_enabled=True,
        metric=TaskDefinition.METRIC_BUY_COUNT,
    ):
        sync_task_progress(user=user, definition=d)


@transaction.atomic
def ping_bot_open(*, user: User) -> dict[str, Any]:
    touched = 0
    claimable_ids: list[int] = []
    for d in TaskDefinition.objects.filter(
        is_enabled=True,
        metric=TaskDefinition.METRIC_BOT_OPEN,
        cadence=TaskDefinition.CADENCE_DAILY,
    ):
        pk = period_key_for(d)
        row, _ = UserTaskProgress.objects.select_for_update().get_or_create(
            user=user,
            definition=d,
            period_key=pk,
            defaults={"progress": 0, "status": UserTaskProgress.STATUS_ACTIVE},
        )
        if row.status == UserTaskProgress.STATUS_ACTIVE and row.progress < d.target_count:
            row.progress = min(int(d.target_count), row.progress + 1)
            row.save(update_fields=["progress", "updated_at"])
            touched += 1
        sync_task_progress(user=user, definition=d)
        row.refresh_from_db()
        pending = ClaimableReward.objects.filter(
            user=user,
            source_type=ClaimableReward.SOURCE_TASK,
            source_id=str(row.id),
            status=ClaimableReward.STATUS_PENDING,
        ).first()
        if pending:
            claimable_ids.append(pending.id)
    return {"ok": True, "touched": touched, "claimable_ids": claimable_ids}


@transaction.atomic
def verify_channel_join(*, user: User, code: str) -> dict[str, Any]:
    """Mark channel_join progress only when Bot API confirms membership (fail closed)."""
    from .services import get_or_create_app_config
    from .telegram_channel import (
        is_telegram_chat_member,
        parse_community_channel,
        resolve_telegram_chat_id,
        _tg_get_chat_member,
    )

    d = TaskDefinition.objects.filter(
        code=(code or "").strip(),
        is_enabled=True,
        metric=TaskDefinition.METRIC_CHANNEL_JOIN,
    ).first()
    if not d:
        raise ClientError("TASK_NOT_FOUND", "Task not found", 404)

    channel = str((d.metadata or {}).get("channel_username") or "").lstrip("@").strip()
    chat = resolve_telegram_chat_id(channel) if channel else None
    if not chat:
        cfg = get_or_create_app_config()
        chat = parse_community_channel(cfg.community_url)
    if not chat:
        raise ClientError("TASK_NOT_CONFIGURED", "Channel task is not configured", 503)

    cfg = get_or_create_app_config()
    token = (getattr(cfg, "bot_token", None) or "").strip()
    if not token or not user.telegram_id:
        raise ClientError(
            "TASK_VERIFY_UNAVAILABLE",
            "Channel verification is temporarily unavailable",
            503,
        )

    member = _tg_get_chat_member(token, chat, int(user.telegram_id))
    if member is None:
        raise ClientError(
            "TASK_VERIFY_UNAVAILABLE",
            "Channel verification is temporarily unavailable",
            503,
        )
    if not is_telegram_chat_member(str(member.get("status") or "")):
        raise ClientError("NOT_SUBSCRIBED", "Subscribe to the channel first", 400)

    pk = period_key_for(d)
    row, _ = UserTaskProgress.objects.select_for_update().get_or_create(
        user=user,
        definition=d,
        period_key=pk,
        defaults={"progress": 0, "status": UserTaskProgress.STATUS_ACTIVE},
    )
    if row.status == UserTaskProgress.STATUS_ACTIVE:
        row.progress = max(row.progress, int(d.target_count or 1))
        row.save(update_fields=["progress", "updated_at"])
    sync_task_progress(user=user, definition=d)
    row.refresh_from_db()
    claimable_id = None
    pending = ClaimableReward.objects.filter(
        user=user,
        source_type=ClaimableReward.SOURCE_TASK,
        source_id=str(row.id),
        status=ClaimableReward.STATUS_PENDING,
    ).first()
    if pending:
        claimable_id = pending.id
    return {
        "ok": True,
        "status": row.status,
        "progress": row.progress,
        "claimable_id": claimable_id,
    }


def list_tasks_for_user(
    *,
    user: User,
    page: int = 1,
    page_size: int = 20,
    tab: str = "",
) -> dict[str, Any]:
    sync_task_progress(user=user)
    defs = list(TaskDefinition.objects.filter(is_enabled=True).order_by("sort_order", "id"))
    tab_key = (tab or "").strip().lower()
    if tab_key in {"special", "osobye", "особые"}:
        # Daily check-in leads the tab, then the channel task, then anything else special.
        special_order = {
            TaskDefinition.METRIC_BOT_OPEN: 0,
            TaskDefinition.METRIC_CHANNEL_JOIN: 1,
        }
        defs = [d for d in defs if d.metric in special_order]
        defs.sort(key=lambda d: (special_order[d.metric], d.sort_order, d.id))
    elif tab_key in {"referrals", "referral", "invite"}:
        defs = [d for d in defs if d.metric == TaskDefinition.METRIC_INVITE_COUNT]
    elif tab_key in {"buys", "buy", "purchase"}:
        defs = [d for d in defs if d.metric == TaskDefinition.METRIC_BUY_COUNT]

    total = len(defs)
    page = max(int(page or 1), 1)
    page_size = max(1, min(int(page_size or 20), 50))
    slice_defs = defs[(page - 1) * page_size : page * page_size]

    items = []
    for d in slice_defs:
        pk = period_key_for(d)
        row = UserTaskProgress.objects.filter(user=user, definition=d, period_key=pk).first()
        claimable_id = None
        if row and row.status in {
            UserTaskProgress.STATUS_COMPLETED,
            UserTaskProgress.STATUS_CLAIMED,
        }:
            pending = ClaimableReward.objects.filter(
                user=user,
                source_type=ClaimableReward.SOURCE_TASK,
                source_id=str(row.id),
                status=ClaimableReward.STATUS_PENDING,
            ).first()
            if pending:
                claimable_id = pending.id
        items.append(
            {
                "code": d.code,
                "title": d.title,
                "description": d.description,
                "cadence": d.cadence,
                "metric": d.metric,
                "target_count": d.target_count,
                "reward_amount": str(d.reward_amount),
                "reward_asset": d.reward_asset,
                "period_key": pk,
                "progress": int(row.progress) if row else 0,
                "status": row.status if row else UserTaskProgress.STATUS_ACTIVE,
                "requires_proof": d.requires_proof,
                "claimable_id": claimable_id,
                "metadata": d.metadata or {},
            }
        )
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": items,
    }


def seed_default_tasks() -> int:
    """Create default task definitions if missing. Never overwrite admin edits.

    Defaults: open=1, channel=3, invite 2/4/8, buy 4/8/16.
    """
    defaults = [
        ("invite_1", "Invite 1 friend", TaskDefinition.CADENCE_ONCE, TaskDefinition.METRIC_INVITE_COUNT, 1, "2", 0),
        ("invite_2", "Invite 2 friends", TaskDefinition.CADENCE_ONCE, TaskDefinition.METRIC_INVITE_COUNT, 2, "4", 1),
        ("invite_3", "Invite 3 friends", TaskDefinition.CADENCE_ONCE, TaskDefinition.METRIC_INVITE_COUNT, 3, "8", 2),
        ("buy_daily_1", "Complete 1 buy today", TaskDefinition.CADENCE_DAILY, TaskDefinition.METRIC_BUY_COUNT, 1, "4", 10),
        ("buy_daily_2", "Complete 2 buys today", TaskDefinition.CADENCE_DAILY, TaskDefinition.METRIC_BUY_COUNT, 2, "8", 11),
        ("buy_daily_3", "Complete 3 buys today", TaskDefinition.CADENCE_DAILY, TaskDefinition.METRIC_BUY_COUNT, 3, "16", 12),
        ("bot_open_daily", "Open the app", TaskDefinition.CADENCE_DAILY, TaskDefinition.METRIC_BOT_OPEN, 1, "1", 20),
        ("channel_join_1", "Join news channel", TaskDefinition.CADENCE_ONCE, TaskDefinition.METRIC_CHANNEL_JOIN, 1, "3", 21),
    ]
    created = 0
    for code, title, cadence, metric, target, reward, sort in defaults:
        existing = TaskDefinition.objects.filter(code=code).first()
        if existing:
            # Only fill missing channel_username key; do not rewrite rewards/titles.
            if metric == TaskDefinition.METRIC_CHANNEL_JOIN:
                meta = dict(existing.metadata or {})
                if "channel_username" not in meta:
                    meta["channel_username"] = ""
                    existing.metadata = meta
                    existing.save(update_fields=["metadata", "updated_at"])
            continue
        meta: dict = {}
        if metric == TaskDefinition.METRIC_CHANNEL_JOIN:
            meta["channel_username"] = ""
        TaskDefinition.objects.create(
            code=code,
            title=title,
            description="",
            cadence=cadence,
            metric=metric,
            target_count=target,
            reward_amount=Decimal(reward),
            reward_asset="STARS",
            is_enabled=True,
            sort_order=sort,
            requires_proof=False,
            metadata=meta,
        )
        created += 1
    return created
