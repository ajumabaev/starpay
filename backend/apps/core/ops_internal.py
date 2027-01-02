"""Read models and call existing admin mutations for the console ops panel.

Money leaves this module as decimal strings. No float.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta

import httpx
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from django.db.models import Count, Max, Q, Sum
from django.utils import timezone

from . import partner_debt
from .exceptions import ClientError
from .models import BuyOrder, Partner, User
from .risk.freeze_policy import FREEZE_SOURCE_PARTNER, partner_can_unfreeze

OPS_TZ = ZoneInfo("Asia/Tashkent")
IN_PROGRESS = (
    BuyOrder.STATUS_PENDING_PAYMENT,
    BuyOrder.STATUS_PAID,
    BuyOrder.STATUS_FULFILLING,
    BuyOrder.STATUS_SWAPPING,
    BuyOrder.STATUS_SENDING,
    BuyOrder.STATUS_FROZEN,
)
PAGE_MAX = 100

# Console visibility toggle (code-level, not exposed in admin UI).
# When True, client/customer data is hidden from the console API.
CONSOLE_HIDE_CLIENTS = True


def money_str(value) -> str:
    dec = Decimal(value or 0)
    return format(dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


def crypto_str(value) -> str:
    dec = Decimal(value or 0)
    text = format(dec, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if timezone.is_naive(value):
        value = timezone.make_aware(value, timezone.get_current_timezone())
    return value.isoformat()


def _day_start() -> datetime:
    now = timezone.now().astimezone(OPS_TZ)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def _clamp(limit: int, offset: int) -> tuple[int, int]:
    safe_limit = 20 if limit <= 0 else min(limit, PAGE_MAX)
    safe_offset = 0 if offset < 0 else offset
    return safe_limit, safe_offset


def _orders():
    return BuyOrder.objects.exclude(status=BuyOrder.STATUS_QUOTE).select_related("user", "asset")


def _counterparty(order: BuyOrder) -> str:
    recipient = (getattr(order, "recipient", "") or "").strip().lstrip("@")
    if recipient:
        return recipient
    return (order.destination_address or "").strip()


def _client_name(user: User) -> str:
    return f"{(user.telegram_first_name or '').strip()} {(user.telegram_last_name or '').strip()}".strip()


def _photo_url(user: User) -> str:
    photo = getattr(user, "profile_photo", None)
    if photo is None or not getattr(photo, "name", ""):
        return ""
    try:
        return photo.url or ""
    except Exception:
        return ""


def _discount_fiat(order: BuyOrder) -> str:
    before = order.amount_fiat_before_discount
    after = order.amount_fiat
    if before is None or after is None:
        return "0.00"
    delta = Decimal(before) - Decimal(after)
    if delta <= 0:
        return "0.00"
    return money_str(delta)


def _gift_line(order: BuyOrder) -> dict | None:
    meta = order.metadata if isinstance(order.metadata, dict) else {}
    product = str(meta.get("product_type") or "").strip().lower()
    symbol = (order.asset.symbol if order.asset_id else "").upper()
    if product != "gifts" and symbol != "GIFTS":
        return None
    titles = meta.get("gift_titles") if isinstance(meta.get("gift_titles"), dict) else {}
    title = str(titles.get("ru") or titles.get("en") or titles.get("uz") or "").strip()
    gift_id = str(meta.get("telegram_gift_id") or "").strip()
    photo = ""
    for key in ("preview_url", "thumb_url"):
        raw = str(meta.get(key) or "").strip()
        if raw.startswith("https://") and "/api/gifts/" not in raw:
            photo = raw
            break
    if (not title or not photo) and gift_id:
        try:
            from .gift_media_proxy import resolve_gift_snapshot_media_urls
            from .models import TelegramGift

            row = (
                TelegramGift.objects.select_related("media_revision")
                .filter(gift_id=gift_id)
                .first()
            )
            if row is not None and not title:
                title = row.resolve_title("ru") or ""
            if not photo:
                media = resolve_gift_snapshot_media_urls(
                    telegram_gift_id=gift_id,
                    media_revision_id=str(meta.get("media_revision_id") or ""),
                    preview_url=str(meta.get("preview_url") or ""),
                    thumb_url=str(meta.get("thumb_url") or ""),
                )
                candidate = str(media.get("preview_url") or media.get("thumb_url") or "")
                if candidate.startswith("https://") and "/api/gifts/" not in candidate:
                    photo = candidate
        except Exception:
            photo = photo or ""
    return {"title": title or "—", "photo": photo, "quantity": "1"}


def serialize_order(order: BuyOrder, *, detail: bool = False) -> dict:
    user = order.user
    payload = {
        "id": str(order.id),
        "number": order.number,
        "status": order.status,
        "amount_fiat": money_str(order.amount_fiat),
        "fiat_currency": order.fiat_currency,
        "asset_symbol": order.asset.symbol if order.asset_id else "",
        "amount_crypto": crypto_str(order.amount_crypto),
        "counterparty": _counterparty(order),
        "created_at": _iso(order.created_at),
        "updated_at": _iso(order.updated_at),
    }
    if order.status == BuyOrder.STATUS_FROZEN:
        payload["freeze_code"] = order.freeze_code
        payload["can_unfreeze"] = partner_can_unfreeze(order)
    if not CONSOLE_HIDE_CLIENTS:
        payload.update(
            {
                "client_id": user.id,
                "client_name": _client_name(user),
                "client_first_name": (user.telegram_first_name or "").strip(),
                "client_last_name": (user.telegram_last_name or "").strip(),
                "client_photo": _photo_url(user),
                "client_username": (user.telegram_username or "").strip().lstrip("@"),
            }
        )
    if detail:
        payload.update(
            {
                "paid_at": _iso(order.paid_at),
                "completed_at": _iso(order.completed_at),
                "failed_at": _iso(order.failed_at),
                # Risk and staff notes stay inside StarPay; the console localizes freeze_code.
                "failure_reason": "" if order.status == BuyOrder.STATUS_FROZEN else order.failure_reason or "",
                "freeze_reason": order.freeze_reason if order.freeze_source == FREEZE_SOURCE_PARTNER else "",
                "discount_fiat": _discount_fiat(order),
                "gift": _gift_line(order),
            }
        )
    return payload


def _last_seen(user: User):
    stamps = [user.last_bot_interaction_at, user.last_miniapp_at]
    present = [stamp for stamp in stamps if stamp is not None]
    return max(present) if present else None


def serialize_customer(
    user: User,
    *,
    orders_count: int | None = None,
    spent=None,
    last_order_at=None,
    online: bool = False,
) -> dict:
    return {
        "id": user.id,
        "telegram_id": user.telegram_id,
        "username": (user.telegram_username or "").strip().lstrip("@"),
        "first_name": user.telegram_first_name or "",
        "last_name": user.telegram_last_name or "",
        "photo": _photo_url(user),
        "is_blocked": bool(user.is_blocked),
        "is_frozen": bool(user.money_ops_frozen),
        "created_at": _iso(user.date_joined),
        "orders_count": int(orders_count or 0),
        "spent": money_str(spent),
        "spent_currency": "UZS",
        "last_order_at": _iso(last_order_at),
        "last_seen_at": _iso(_last_seen(user)),
        "online": bool(online),
    }


def _annotated_customers(qs):
    return qs.annotate(
        orders_count=Count("buy_orders", filter=~Q(buy_orders__status=BuyOrder.STATUS_QUOTE)),
        spent=Sum("buy_orders__amount_fiat", filter=Q(buy_orders__status=BuyOrder.STATUS_COMPLETED)),
        last_order_at=Max("buy_orders__created_at", filter=~Q(buy_orders__status=BuyOrder.STATUS_QUOTE)),
    )


def ops_stats(partner: Partner) -> dict:
    """The partner's own orders only - never StarPay-wide figures."""
    start = _day_start()
    base = _orders().filter(assigned_partner=partner)
    completed = base.filter(status=BuyOrder.STATUS_COMPLETED, completed_at__gte=start)
    sales = completed.aggregate(v=Sum("amount_fiat"))["v"] or Decimal("0")
    rates = {product: str(partner.commission_for(product)) for product in Partner.COMMISSION_PRODUCTS}
    return {
        "orders_today": base.filter(created_at__gte=start).count(),
        "completed_today": completed.count(),
        "in_progress": base.filter(status__in=IN_PROGRESS).count(),
        "revenue_today": money_str(sales),
        "revenue_currency": "UZS",
        "commission": {"default": str(partner.commission_percent), **rates},
        "debt": partner_debt.summary(partner),
        "clients_hidden": CONSOLE_HIDE_CLIENTS,
    }


def pay_debt(partner: Partner) -> dict:
    return partner_debt.serialize_invoice(partner_debt.create_invoice(partner))

def _search_orders(qs, q: str):
    text = (q or "").strip()
    if not text:
        return qs
    names = {field.name for field in qs.model._meta.get_fields()}
    needle = text.lstrip("@")
    cond = Q(user__telegram_username__icontains=needle)
    if "recipient" in names:
        cond |= Q(recipient__icontains=needle)
    if "destination_address" in names:
        cond |= Q(destination_address__icontains=text)
    if text.isdigit():
        cond |= Q(number=int(text))
    return qs.filter(cond)


_ORDER_STATUS_GROUPS = {
    "pending_payment": ("pending_payment", "quote"),
    "paid": ("paid",),
    "processing": ("fulfilling", "swapping", "sending"),
    "completed": ("completed",),
    "failed": ("failed",),
    "frozen": ("frozen",),
    "cancelled": ("cancelled", "expired"),
}


def _period_start(days: int):
    if days <= 0:
        return None
    now = timezone.now().astimezone(OPS_TZ)
    return (now - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)


def list_orders(
    partner: Partner,
    *,
    limit: int,
    offset: int,
    q: str,
    status: str = "",
    days: int = 0,
    client_id: int = 0,
) -> dict:
    limit, offset = _clamp(limit, offset)
    qs = _search_orders(_orders().filter(assigned_partner=partner), q)
    if status:
        qs = qs.filter(status__in=_ORDER_STATUS_GROUPS.get(status, (status,)))
    since = _period_start(days)
    if since is not None:
        qs = qs.filter(created_at__gte=since)
    if client_id and not CONSOLE_HIDE_CLIENTS:
        qs = qs.filter(user_id=client_id)
    rows = qs.order_by("-created_at")[offset : offset + limit]
    return {"items": [serialize_order(row) for row in rows], "total": qs.count()}


def _partner_order(partner: Partner, order_id: str) -> BuyOrder:
    try:
        parsed = uuid.UUID(order_id)
    except ValueError as exc:
        raise ClientError("ORDER_NOT_FOUND", "Order not found", 404) from exc
    order = _orders().filter(id=parsed, assigned_partner=partner).first()
    if order is None:
        raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)
    return order


def get_order(partner: Partner, order_id: str) -> dict:
    return serialize_order(_partner_order(partner, order_id), detail=True)


def run_order_action(partner: Partner, order_id: str, action: str, *, reason: str = "") -> dict:
    from .risk.freeze import admin_freeze_order, admin_unfreeze_order
    from .services import admin_process_order

    # No "complete" here: only StarPay staff can mark an order completed.
    actions = {
        "process": lambda: admin_process_order(order_id=order_id),
        "freeze": lambda: admin_freeze_order(order_id=order_id, reason=reason, by_partner=True),
        "unfreeze": lambda: admin_unfreeze_order(order_id=order_id, by_partner=True),
    }
    handler = actions.get(action)
    if handler is None:
        raise ClientError("ACTION_NOT_FOUND", "Unknown action", 404)
    _partner_order(partner, order_id)
    handler()
    return get_order(partner, order_id)


def _customers():
    return User.objects.filter(is_superuser=False).exclude(telegram_id=None)


def _search_customers(qs, q: str):
    text = (q or "").strip()
    if not text:
        return qs
    needle = text.lstrip("@")
    cond = (
        Q(telegram_username__icontains=needle)
        | Q(telegram_first_name__icontains=text)
        | Q(telegram_last_name__icontains=text)
    )
    if text.isdigit():
        cond |= Q(telegram_id=int(text))
    return qs.filter(cond)


def _customer_payload(user: User, *, online: bool = False) -> dict:
    return serialize_customer(
        user,
        orders_count=user.orders_count,
        spent=user.spent,
        last_order_at=user.last_order_at,
        online=online,
    )


def list_customers(*, limit: int, offset: int, q: str, status: str = "", days: int = 0) -> dict:
    if CONSOLE_HIDE_CLIENTS:
        return {"items": [], "total": 0}
    limit, offset = _clamp(limit, offset)
    qs = _search_customers(_customers(), q)
    state = (status or "").strip()
    if state == "blocked":
        qs = qs.filter(is_blocked=True)
    elif state == "frozen":
        qs = qs.filter(money_ops_frozen=True, is_blocked=False)
    elif state == "active":
        qs = qs.filter(is_blocked=False, money_ops_frozen=False)
    start = _period_start(days)
    if start is not None:
        qs = qs.filter(date_joined__gte=start)
    qs = _annotated_customers(qs).order_by("-date_joined", "-id")
    total = qs.count()
    page = list(qs[offset : offset + limit])
    from .presence import online_map

    flags = online_map([user.id for user in page])
    items = [_customer_payload(user, online=bool(flags.get(user.id))) for user in page]
    return {"items": items, "total": total}


_SESSION_LOCATION_KINDS = frozenset({"login", "session_start"})

_PLATFORM_LABEL = {
    "ios": "iOS",
    "android": "Android",
    "tdesktop": "Telegram Desktop",
    "macos": "macOS",
    "web": "Web",
    "weba": "Telegram Web",
    "webk": "Telegram Web",
}


def _place(raw) -> str:
    if not isinstance(raw, dict):
        return ""
    for key in ("location", "city", "country"):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    geo = raw.get("geo")
    if isinstance(geo, dict):
        return _place(geo)
    return ""


def _agent_label(agent: str) -> str:
    text = (agent or "").lower()
    if "iphone" in text or "ipad" in text or "ios" in text:
        return "iOS"
    if "android" in text:
        return "Android"
    if "windows" in text:
        return "Windows"
    if "mac os" in text or "macintosh" in text:
        return "macOS"
    if "linux" in text:
        return "Linux"
    if "telegram" in text:
        return "Telegram"
    return ""


def _device_label(snap) -> str:
    platform = (getattr(snap, "tg_platform", "") or "").strip().lower()
    if platform in _PLATFORM_LABEL:
        return _PLATFORM_LABEL[platform]
    if platform:
        return platform[:32]
    return _agent_label(getattr(snap, "user_agent", "") or "")


_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_PATH_LANGS = {"ru", "uz", "en"}
_CATEGORY_PAGES = {
    "stars": "STARS",
    "premium": "PREMIUM",
    "gifts": "GIFTS",
    "nfts": "NFT",
}
_SUBJECT_PREFIX = {
    "order": "order",
    "subscription_order": "sub",
    "crypto_operation": "topup",
}


def _is_uuid(value: str) -> bool:
    return bool(_UUID_RE.match(value or ""))


def _path_parts(path: str) -> list[str]:
    return [part for part in (path or "").split("/") if part and part.lower() not in _PATH_LANGS]


def _classify_path(path: str) -> tuple[str, str]:
    """Kind plus a detail token. Refs stay prefixed until labels are loaded."""
    parts = _path_parts(path)
    if not parts:
        return "page_viewed", "home"
    if parts[0] == "orders" and len(parts) >= 2 and _is_uuid(parts[1]):
        return "order_viewed", f"order:{parts[1]}"
    if len(parts) >= 3 and parts[0] == "subscriptions" and parts[1] == "orders" and _is_uuid(parts[2]):
        return "order_viewed", f"sub:{parts[2]}"
    if len(parts) >= 3 and parts[0] == "balance" and parts[1] == "topup" and _is_uuid(parts[2]):
        return "order_viewed", f"topup:{parts[2]}"
    if parts[0] == "gifts" and len(parts) >= 2:
        return "product_viewed", f"gift:{parts[1]}"
    if parts[0] == "nfts" and len(parts) >= 2:
        return "product_viewed", f"nft:{parts[1]}"
    if len(parts) >= 3 and parts[0] == "inventory" and parts[1] == "gifts":
        return "product_viewed", f"gift:{parts[2]}"
    if len(parts) >= 3 and parts[0] == "inventory" and parts[1] == "premium" and parts[2].isdigit():
        return "product_viewed", f"premium:{parts[2]}"
    if len(parts) == 1 and parts[0] in _CATEGORY_PAGES:
        return "category_viewed", _CATEGORY_PAGES[parts[0]]
    key_parts = [
        part
        for part in parts
        if not _is_uuid(part) and not (part.isdigit() and len(part) > 6)
    ]
    return "page_viewed", "/".join(key_parts) or "home"


def _subject_ref(snap) -> str:
    prefix = _SUBJECT_PREFIX.get((getattr(snap, "subject_type", "") or "").strip())
    sid = (getattr(snap, "subject_id", "") or "").strip()
    if prefix and sid:
        return f"{prefix}:{sid}"
    return ""


def _activity_labels(refs: set[str]) -> dict[str, str]:
    from . import models as core_models

    grouped: dict[str, set[str]] = {}
    for ref in refs:
        kind, _, value = ref.partition(":")
        if value:
            grouped.setdefault(kind, set()).add(value)
    labels: dict[str, str] = {}

    def remember(model_name: str, prefix: str) -> None:
        ids = grouped.get(prefix) or set()
        model = getattr(core_models, model_name, None)
        if not ids or model is None:
            return
        for pk, number in model.objects.filter(id__in=list(ids)).values_list("id", "number"):
            labels[f"{prefix}:{pk}"] = str(number)

    remember("BuyOrder", "order")
    remember("SubscriptionOrder", "sub")
    remember("CryptoOperation", "topup")

    gift_ids = grouped.get("gift") or set()
    gift_model = getattr(core_models, "TelegramGift", None)
    if gift_ids and gift_model is not None:
        for gift in gift_model.objects.filter(gift_id__in=list(gift_ids)):
            labels[f"gift:{gift.gift_id}"] = gift.resolve_title("ru") or str(gift.gift_id)

    nft_ids = grouped.get("nft") or set()
    nft_model = getattr(core_models, "NftAsset", None)
    if nft_ids and nft_model is not None:
        for row in nft_model.objects.filter(slug__in=list(nft_ids)):
            title = row.display_name().strip() if hasattr(row, "display_name") else ""
            if title:
                labels[f"nft:{row.slug}"] = title
    return labels


def _public_detail(ref: str, labels: dict[str, str]) -> str:
    if not ref:
        return ""
    if ref in labels:
        return labels[ref]
    if ref.startswith("premium:"):
        months = ref.split(":", 1)[1]
        return f"Premium · {months}" if months else "Premium"
    if ref.startswith(("gift:", "nft:")):
        return ref.split(":", 1)[1][:180]
    if ":" in ref:
        return ""
    return ref[:180]


def _customer_trace(user_id: int) -> dict:
    from .models import ActionSnapshot, AnalyticsEvent
    from .user_sessions import rollup_user_sessions

    rolled = rollup_user_sessions(user_id, limit=30, lookback_days=90)
    since = timezone.now() - timedelta(days=90)
    recent_snaps = list(
        ActionSnapshot.objects.filter(user_id=user_id, captured_at__gte=since).order_by("captured_at")[:400]
    )
    snaps_by_sid: dict[str, list[ActionSnapshot]] = {}
    for snap in recent_snaps:
        sid = (snap.session_id or "").strip()
        if sid:
            snaps_by_sid.setdefault(sid, []).append(snap)
    now = timezone.now()

    def snap_for(row):
        candidates = list(snaps_by_sid.get(row.session_id) or [])
        if not candidates:
            window_end = row.ended_at + timedelta(minutes=2)
            candidates = [
                snap
                for snap in recent_snaps
                if row.started_at <= snap.captured_at <= window_end
            ]
        if not candidates:
            return None
        for snap in reversed(candidates):
            if _device_label(snap):
                return snap
        return candidates[-1]

    def location_for(row) -> str:
        same_sid = [
            snap
            for snap in (snaps_by_sid.get(row.session_id) or [])
            if (snap.kind or "") in _SESSION_LOCATION_KINDS
        ]
        for snap in reversed(same_sid):
            loc = _place(snap.raw)
            if loc:
                return loc
        window_end = row.ended_at + timedelta(minutes=2)
        nearest_loc = ""
        nearest_delta = None
        for snap in recent_snaps:
            if (snap.kind or "") not in _SESSION_LOCATION_KINDS:
                continue
            if snap.captured_at < row.started_at or snap.captured_at > window_end:
                continue
            loc = _place(snap.raw)
            if not loc:
                continue
            delta = abs((snap.captured_at - row.started_at).total_seconds())
            if nearest_delta is None or delta < nearest_delta:
                nearest_loc = loc
                nearest_delta = delta
        return nearest_loc

    sessions = []
    for index, row in enumerate(rolled, start=1):
        snap = snap_for(row)
        active = (now - row.last_seen_at).total_seconds() < 120
        sessions.append(
            {
                "id": index,
                "client_session_id": row.session_id,
                "device_label": _device_label(snap) if snap else "—",
                "device_type": ((snap.tg_platform if snap else "") or "web")[:32],
                "ip_address": (snap.client_ip if snap else "") or "",
                "location": location_for(row),
                "started_at": _iso(row.started_at),
                "last_active_at": _iso(row.last_seen_at),
                "ended_at": None if active else _iso(row.ended_at),
                "active": active,
            }
        )

    latest = (
        ActionSnapshot.objects.filter(user_id=user_id).order_by("-captured_at").first()
    )
    phone = ""
    if latest and isinstance(latest.raw, dict):
        phone = str(latest.raw.get("phone") or "").strip()
    known_device = ""
    for row in sessions:
        label = (row.get("device_label") or "").strip()
        if label and label != "—":
            known_device = label
            break
    if not known_device and latest is not None:
        known_device = (_device_label(latest) or "").strip()
    known_location = ""
    for row in sessions:
        loc = (row.get("location") or "").strip()
        if loc:
            known_location = loc
            break

    kind_by_snap = {
        "login": "login",
        "create_order": "order_created",
        "checkout": "checkout",
    }
    snaps = list(
        ActionSnapshot.objects.filter(
            user_id=user_id,
            kind__in=tuple(kind_by_snap),
        ).order_by("-captured_at")[:40]
    )
    events = list(
        AnalyticsEvent.objects.filter(
            user_id=user_id,
            event_type__in=("session_start", "page_view"),
        ).order_by("-created_at")[:40]
    )
    refs: set[str] = set()
    classified: list[tuple[str, str]] = []
    for event in events:
        if (event.event_type or "").strip() == "session_start":
            _kind, ref = _classify_path(event.path or "")
            classified.append(("login", ref))
            if ":" in ref:
                refs.add(ref)
            continue
        kind, ref = _classify_path(event.path or "")
        classified.append((kind, ref))
        if ":" in ref:
            refs.add(ref)
    for snap in snaps:
        if snap.kind == "login":
            continue
        ref = _subject_ref(snap)
        if ref:
            refs.add(ref)
    labels = _activity_labels(refs)

    activity = []
    number = 1
    for snap in snaps:
        if snap.kind == "login":
            detail = _device_label(snap)
        else:
            detail = _public_detail(_subject_ref(snap), labels)
        activity.append(
            {
                "id": number,
                "kind": kind_by_snap[snap.kind],
                "detail": detail[:180],
                "created_at": _iso(snap.captured_at),
            }
        )
        number += 1
    for event, (kind, ref) in zip(events, classified):
        detail = _public_detail(ref, labels)
        activity.append(
            {
                "id": number,
                "kind": kind,
                "detail": detail[:180],
                "created_at": _iso(event.created_at),
            }
        )
        number += 1
    activity.sort(key=lambda row: row["created_at"] or "", reverse=True)
    return {
        "phone": phone or None,
        "device": known_device or None,
        "location": known_location or None,
        "activity": activity[:50],
        "sessions": sessions,
    }


def _bot_file_id(token: str) -> str:
    from .telegram_channel import _tg_post

    me = _tg_post(token, "getMe", {}) or {}
    try:
        bot_id = int(me.get("id") or 0)
    except (TypeError, ValueError):
        bot_id = 0
    if bot_id:
        photos = _tg_post(token, "getUserProfilePhotos", {"user_id": bot_id, "limit": 1}) or {}
        groups = photos.get("photos") if isinstance(photos, dict) else None
        if groups and groups[0]:
            file_id = str((groups[0][-1] or {}).get("file_id") or "")
            if file_id:
                return file_id
    username = str(me.get("username") or "").strip().lstrip("@")
    if username:
        chat = _tg_post(token, "getChat", {"chat_id": f"@{username}"}) or {}
        photo = chat.get("photo") if isinstance(chat, dict) else None
        if isinstance(photo, dict):
            return str(photo.get("big_file_id") or photo.get("small_file_id") or "")
    return ""


def bot_public() -> dict:
    from .services import get_or_create_app_config
    from .telegram_channel import _tg_post

    cfg = get_or_create_app_config()
    token = (getattr(cfg, "bot_token", None) or "").strip()
    username = (getattr(cfg, "bot_username", None) or "").strip().lstrip("@")
    first = ""
    last = ""
    has_photo = False
    if token:
        me = _tg_post(token, "getMe", {}) or {}
        first = str(me.get("first_name") or "").strip()
        last = str(me.get("last_name") or "").strip()
        username = str(me.get("username") or username).strip().lstrip("@")
        has_photo = bool(_bot_file_id(token))
    return {
        "username": username,
        "first_name": first,
        "last_name": last,
        "has_photo": has_photo,
    }


def bot_photo_bytes() -> tuple[bytes, str]:
    from django.core.cache import cache

    from .services import get_or_create_app_config
    from .telegram_channel import _tg_get_file_path, _tg_post

    cfg = get_or_create_app_config()
    token = (getattr(cfg, "bot_token", None) or "").strip()
    if not token:
        raise ClientError("BOT_PHOTO_MISSING", "Bot photo is not available", 404)
    me = _tg_post(token, "getMe", {}) or {}
    try:
        bot_id = int(me.get("id") or 0)
    except (TypeError, ValueError):
        bot_id = 0
    cache_key = f"ops:bot-photo:{bot_id}"
    cached = cache.get(cache_key) if bot_id else None
    if isinstance(cached, tuple) and len(cached) == 2 and cached[0]:
        return cached
    file_id = _bot_file_id(token)
    path = _tg_get_file_path(token, file_id) if file_id else None
    if not path:
        raise ClientError("BOT_PHOTO_MISSING", "Bot photo is not available", 404)
    try:
        response = httpx.get(f"https://api.telegram.org/file/bot{token}/{path}", timeout=15.0)
    except httpx.HTTPError as exc:
        raise ClientError("BOT_PHOTO_MISSING", "Bot photo is not available", 404) from exc
    if response.status_code >= 400 or not response.content:
        raise ClientError("BOT_PHOTO_MISSING", "Bot photo is not available", 404)
    content_type = (response.headers.get("content-type") or "image/jpeg").split(";", 1)[0]
    payload = (response.content, content_type)
    if bot_id:
        cache.set(cache_key, payload, 6 * 3600)
    return payload


def get_customer(customer_id: int) -> dict:
    if CONSOLE_HIDE_CLIENTS:
        raise ClientError("CUSTOMER_NOT_FOUND", "Customer not found", 404)
    user = _annotated_customers(_customers()).filter(id=customer_id).first()
    if user is None:
        raise ClientError("CUSTOMER_NOT_FOUND", "Customer not found", 404)
    from .presence import is_online

    payload = _customer_payload(user, online=is_online(user.id))
    payload.update(_customer_trace(user.id))
    return payload
