"""Gift / premium inventory events and unified history (with NFT)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from django.db.models import QuerySet

from .models import (
    User,
    UserGift,
    UserGiftEvent,
    UserNftEvent,
    UserPremiumEvent,
    UserPremiumGrant,
)
from .numbering import LOCK_INVENTORY_HISTORY_EVENT, create_with_unique_number


def next_inventory_history_event_number() -> int:
    """Next global inventory-history operation number (NFT + gift + premium)."""
    from .numbering import advisory_xact_lock

    advisory_xact_lock(LOCK_INVENTORY_HISTORY_EVENT)
    peak = 0
    for model in (UserNftEvent, UserGiftEvent, UserPremiumEvent):
        last = model.objects.order_by("-number").values_list("number", flat=True).first()
        if last and int(last) > peak:
            peak = int(last)
    return peak + 1


def create_inventory_history_event(model, **fields):
    """Create a timeline row with a unique public operation number."""
    return create_with_unique_number(
        lock_key=LOCK_INVENTORY_HISTORY_EVENT,
        allocate=next_inventory_history_event_number,
        create=lambda num: model.objects.create(number=num, **fields),
        label=model.__name__,
    )


def _gift_title(row: UserGift, *, locale: str = "en") -> str:
    gift = row.telegram_gift
    if gift is None:
        return ""
    return (gift.resolve_title(locale) or gift.resolve_title("en") or "").strip()[:128]


def record_gift_event(
    *,
    user: User | None,
    user_gift: UserGift,
    kind: str,
    payload: dict[str, Any] | None = None,
    locale: str = "en",
) -> UserGiftEvent | None:
    if user is None:
        user = user_gift.user
    if user is None:
        return None
    gift = user_gift.telegram_gift
    base = dict(payload or {})
    status = str(base.get("status") or "").strip().lower()
    if not status:
        if kind == UserGiftEvent.KIND_WITHDRAW_STARTED:
            status = "pending"
        elif kind == UserGiftEvent.KIND_WITHDRAW_FAILED:
            status = "failed"
        else:
            status = "completed"
        base["status"] = status
    return create_inventory_history_event(
        UserGiftEvent,
        user=user,
        user_gift=user_gift,
        gift_row_id=user_gift.id,
        catalog_gift_id=(gift.gift_id if gift else "")[:64],
        title_snapshot=_gift_title(user_gift, locale=locale),
        kind=kind,
        payload=base,
    )


def record_gift_credited(*, user_gift: UserGift, locale: str = "en", **extra: Any) -> UserGiftEvent | None:
    payload = {"status": "completed", "source": user_gift.source, **extra}
    return record_gift_event(
        user=user_gift.user,
        user_gift=user_gift,
        kind=UserGiftEvent.KIND_CREDITED,
        payload=payload,
        locale=locale,
    )


def record_premium_grant(
    *,
    user: User,
    months: int,
    source: str,
    prize_award=None,
    metadata: dict[str, Any] | None = None,
) -> UserPremiumGrant:
    grant = UserPremiumGrant.objects.create(
        user=user,
        premium_months=int(months),
        source=source,
        status=UserPremiumGrant.STATUS_IN_INVENTORY,
        metadata=dict(metadata or {}),
        prize_award=prize_award,
    )
    record_premium_event(
        user=user,
        grant=grant,
        kind=UserPremiumEvent.KIND_CREDITED,
        payload={"status": "completed", "source": source},
    )
    return grant


def record_premium_event(
    *,
    user: User | None,
    grant: UserPremiumGrant,
    kind: str,
    payload: dict[str, Any] | None = None,
) -> UserPremiumEvent | None:
    if user is None:
        user = grant.user
    base = dict(payload or {})
    status = str(base.get("status") or "").strip().lower()
    if not status:
        if kind == UserPremiumEvent.KIND_REDEEM_STARTED:
            status = "pending"
        elif kind == UserPremiumEvent.KIND_REDEEM_FAILED:
            status = "failed"
        else:
            status = "completed"
        base["status"] = status
    return create_inventory_history_event(
        UserPremiumEvent,
        user=user,
        grant=grant,
        grant_row_id=grant.id,
        premium_months=int(grant.premium_months or 0),
        kind=kind,
        payload=base,
    )


def gift_event_to_api_dict(event: UserGiftEvent, *, locale: str = "en") -> dict[str, Any]:
    from .gift_media_proxy import gift_public_media_urls

    payload = event.payload if isinstance(event.payload, dict) else {}
    status = str(payload.get("status") or "").strip().lower()
    if status not in {"completed", "pending", "failed"}:
        status = "failed" if event.kind == UserGiftEvent.KIND_WITHDRAW_FAILED else "completed"
        if event.kind == UserGiftEvent.KIND_WITHDRAW_STARTED:
            status = "pending"
    row = event.user_gift
    preview = ""
    if row and row.telegram_gift_id:
        try:
            media = gift_public_media_urls(row.telegram_gift)
            preview = media.get("thumb_url") or media.get("preview_url") or ""
        except Exception:  # noqa: BLE001
            preview = ""
    name = (event.title_snapshot or "").strip()
    if not name and row:
        name = _gift_title(row, locale=locale)
    return {
        "id": str(event.id),
        "number": int(event.number or 0) or None,
        "item_type": "gift",
        "ref_id": str(event.gift_row_id),
        "slug": (event.catalog_gift_id or name or str(event.gift_row_id))[:128],
        "kind": event.kind,
        "status": status,
        "payload": payload,
        "created_at": event.created_at.isoformat(),
        "title": name,
        "name": name,
        "preview_url": preview,
    }


def premium_event_to_api_dict(event: UserPremiumEvent) -> dict[str, Any]:
    payload = event.payload if isinstance(event.payload, dict) else {}
    status = str(payload.get("status") or "").strip().lower()
    if status not in {"completed", "pending", "failed"}:
        status = "failed" if event.kind == UserPremiumEvent.KIND_REDEEM_FAILED else "completed"
        if event.kind == UserPremiumEvent.KIND_REDEEM_STARTED:
            status = "pending"
    months = int(event.premium_months or 0)
    label = f"{months}m"
    return {
        "id": str(event.id),
        "number": int(event.number or 0) or None,
        "item_type": "premium",
        "ref_id": str(event.grant_row_id),
        "slug": label,
        "kind": event.kind,
        "status": status,
        "payload": {**payload, "premium_months": months},
        "created_at": event.created_at.isoformat(),
        "title": label,
        "name": label,
        "preview_url": "",
    }


def user_inventory_premium_unlocked(user: User) -> bool:
    """True once the user has ever received a premium grant in inventory."""
    return UserPremiumGrant.objects.filter(user=user).exists()


def serialize_premium_grant(grant: UserPremiumGrant) -> dict[str, Any]:
    return {
        "id": str(grant.id),
        "premium_months": int(grant.premium_months or 0),
        "source": grant.source,
        "status": grant.status,
        "metadata": grant.metadata if isinstance(grant.metadata, dict) else {},
        "created_at": grant.created_at.isoformat() if grant.created_at else None,
        "updated_at": grant.updated_at.isoformat() if grant.updated_at else None,
    }


def _parse_iso(value: str) -> datetime:
    from django.utils import timezone as dj_timezone
    from django.utils.dateparse import parse_datetime

    parsed = parse_datetime(value or "")
    if parsed is None:
        return dj_timezone.make_aware(datetime.min, dj_timezone.get_current_timezone())
    return parsed


def merged_inventory_history(
    user: User,
    *,
    page: int,
    page_size: int,
    include_nft: bool,
) -> dict[str, Any]:
    from .nft_inventory import nft_inventory_enabled, user_nft_event_to_api_dict

    page = max(int(page or 1), 1)
    page_size = max(min(int(page_size or 20), 100), 1)
    start = (page - 1) * page_size
    need = start + page_size

    nft_qs: QuerySet[UserNftEvent] = UserNftEvent.objects.none()
    nft_total = 0
    if include_nft and nft_inventory_enabled():
        nft_qs = user.nft_events.select_related("asset").order_by("-created_at", "-id")
        nft_total = nft_qs.count()

    gift_qs = user.gift_events.select_related("user_gift", "user_gift__telegram_gift").order_by(
        "-created_at", "-id"
    )
    premium_qs = user.premium_events.order_by("-created_at", "-id")
    gift_total = gift_qs.count()
    premium_total = premium_qs.count()
    total = nft_total + gift_total + premium_total

    locale = (getattr(user, "locale", None) or "en").lower()[:2]
    nft_slice = [
        {**user_nft_event_to_api_dict(event), "item_type": "nft", "ref_id": str(event.id)}
        for event in nft_qs[:need]
    ]
    gift_slice = [gift_event_to_api_dict(event, locale=locale) for event in gift_qs[:need]]
    premium_slice = [premium_event_to_api_dict(event) for event in premium_qs[:need]]

    merged = sorted(
        nft_slice + gift_slice + premium_slice,
        key=lambda row: _parse_iso(str(row.get("created_at") or "")),
        reverse=True,
    )
    items = merged[start : start + page_size]
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": items,
        "has_more": start + len(items) < total,
    }