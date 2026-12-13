"""User NFT custody marketplace: ingest, claim, list/withdraw, reserve, fulfill."""

from __future__ import annotations

import logging
from decimal import Decimal, ROUND_CEILING
from typing import Any

from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from .domain_events import INVENTORY_CHANGED
from .event_bus import publish_user_event
from .exceptions import ClientError
from .models import BuyOrder, NftAsset, RewardLedgerEntry, User, UserNft, UserNftEvent
from .services import (
    get_nft_custody_account,
    nft_inventory_enabled,
)

logger = logging.getLogger(__name__)

DEFAULT_NFT_LIST_MIN_STARS = 1
DEFAULT_NFT_LIST_MAX_STARS = 1_000_000
DEFAULT_NFT_WITHDRAW_FEE_STARS = 25
DEFAULT_NFT_SALE_FEE_PERCENT = Decimal("1.00")
DEFAULT_NFT_SALE_FEE_MIN_STARS = 1


def effective_nft_list_price_bounds(cfg=None) -> tuple[int, int]:
    """Return (min, max) Stars bounds for listing an NFT."""
    from .services import get_or_create_app_config

    config = cfg or get_or_create_app_config()
    min_raw = int(getattr(config, "nft_list_min_stars", DEFAULT_NFT_LIST_MIN_STARS) or 0)
    max_raw = int(getattr(config, "nft_list_max_stars", DEFAULT_NFT_LIST_MAX_STARS) or 0)
    min_stars = max(1, min_raw) if min_raw > 0 else DEFAULT_NFT_LIST_MIN_STARS
    max_stars = max_raw if max_raw > 0 else DEFAULT_NFT_LIST_MAX_STARS
    if max_stars < min_stars:
        max_stars = min_stars
    return min_stars, max_stars


def effective_nft_withdraw_fee_stars(cfg=None) -> int:
    """Stars fee charged when sending a custody NFT to Telegram."""
    from .services import get_or_create_app_config

    config = cfg or get_or_create_app_config()
    raw = int(getattr(config, "nft_withdraw_fee_stars", DEFAULT_NFT_WITHDRAW_FEE_STARS) or 0)
    return max(0, raw)


def compute_nft_sale_fee_stars(price_stars: int, *, cfg=None) -> int:
    """Platform fee withheld from the seller on an inventory marketplace sale."""
    from .services import get_or_create_app_config

    price = int(price_stars)
    if price <= 0:
        return 0
    config = cfg or get_or_create_app_config()
    percent = Decimal(str(getattr(config, "nft_sale_fee_percent", DEFAULT_NFT_SALE_FEE_PERCENT) or 0))
    min_fee = int(getattr(config, "nft_sale_fee_min_stars", DEFAULT_NFT_SALE_FEE_MIN_STARS) or 0)
    min_fee = max(0, min_fee)
    if percent <= 0 and min_fee <= 0:
        return 0
    pct_fee = (Decimal(price) * percent / Decimal("100")).quantize(
        Decimal("1"),
        rounding=ROUND_CEILING,
    )
    fee = max(min_fee, int(pct_fee))
    return min(fee, price)


def compute_nft_sale_seller_net(price_stars: int, *, cfg=None) -> int:
    price = int(price_stars)
    if price <= 0:
        return 0
    return price - compute_nft_sale_fee_stars(price, cfg=cfg)


def assert_valid_list_price(price_stars: int, *, cfg=None) -> int:
    price = int(price_stars)
    min_stars, max_stars = effective_nft_list_price_bounds(cfg)
    if price < min_stars:
        raise ClientError(
            "INVALID_PRICE",
            f"Minimum list price is {min_stars} Stars",
            400,
        )
    if price > max_stars:
        raise ClientError(
            "INVALID_PRICE",
            f"Maximum list price is {max_stars} Stars",
            400,
        )
    return price


def assert_nft_inventory_enabled() -> None:
    if not nft_inventory_enabled():
        raise ClientError("NFT_INVENTORY_DISABLED", "NFT inventory is disabled", 404)


def user_nft_event_to_api_dict(event: UserNftEvent) -> dict[str, Any]:
    asset = event.asset
    slug = (event.slug or "").strip() or (asset.slug if asset else "")
    preview = f"/api/nfts/{slug}/preview-image" if slug else ""
    title = ""
    name = slug
    if asset:
        title = asset.title or ""
        name = asset.display_name() or title or slug
    payload = event.payload if isinstance(event.payload, dict) else {}
    status = str(payload.get("status") or "").strip().lower()
    if status not in {"completed", "pending", "failed"}:
        # Legacy missing events predate explicit status.
        status = "failed" if event.kind == UserNftEvent.KIND_MISSING else "completed"
    return {
        "id": str(event.id),
        "number": int(event.number or 0) or None,
        "slug": slug,
        "kind": event.kind,
        "status": status,
        "payload": payload or {},
        "created_at": event.created_at.isoformat(),
        "title": title,
        "name": name,
        "preview_url": preview,
    }


def custody_deposit_username() -> str:
    acc = get_nft_custody_account()
    if not acc:
        return ""
    return (acc.telegram_username or "").strip().lstrip("@")


DEFAULT_NFT_DEPOSIT_GIFT_GUIDE_IMAGES: tuple[str, ...] = (
    "/inventory/deposit-guide/step-1.jpg",
    "/inventory/deposit-guide/step-2.jpg",
    "/inventory/deposit-guide/step-3.jpg",
    "/inventory/deposit-guide/step-4.jpg",
)


def deposit_gift_guide_images() -> list[str]:
    """1:1 guide frames for the gift-deposit ActionSheet (scroll-x)."""
    from .deposit_gift_guide import deposit_gift_guide_frame_rows
    from .services import get_or_create_app_config

    cfg = get_or_create_app_config()
    rows = deposit_gift_guide_frame_rows(cfg)
    urls = [
        str(row["url"]).strip()
        for row in rows
        if str(row.get("url") or "").strip() and not row.get("file_missing")
    ]
    if urls:
        return urls
    return list(DEFAULT_NFT_DEPOSIT_GIFT_GUIDE_IMAGES)


def _publish_inventory(user_id: int | None, *, slug: str = "", status: str = "") -> None:
    if not user_id:
        return
    publish_user_event(
        int(user_id),
        INVENTORY_CHANGED,
        data={"slug": slug, "status": status},
    )


def record_nft_event(
    user: User | None,
    *,
    slug: str,
    kind: str,
    asset: NftAsset | None = None,
    payload: dict[str, Any] | None = None,
) -> UserNftEvent | None:
    if user is None:
        return None
    from .inventory_tracking import create_inventory_history_event

    return create_inventory_history_event(
        UserNftEvent,
        user=user,
        asset=asset,
        slug=(slug or "").strip(),
        kind=kind,
        payload=payload or {},
    )


def _link_facets(asset: NftAsset) -> None:
    from .models import NftGiftBackdrop, NftGiftCollection, NftGiftModel, NftGiftSymbol

    changed: list[str] = []
    base_id = int(asset.base_gift_id or 0)
    name = (asset.collection_name or asset.title or "").strip()[:256]
    if base_id:
        coll, _ = NftGiftCollection.objects.get_or_create(
            base_gift_id=base_id,
            defaults={"name": name or str(base_id), "is_active": True},
        )
        if name and coll.name != name:
            coll.name = name
            coll.is_active = True
            coll.save(update_fields=["name", "is_active", "updated_at"])
        if asset.collection_ref_id != coll.id:
            asset.collection_ref = coll
            changed.append("collection_ref")

    for attr, model_cls, field in (
        ("model", NftGiftModel, "model_ref"),
        ("backdrop", NftGiftBackdrop, "backdrop_ref"),
        ("symbol", NftGiftSymbol, "symbol_ref"),
    ):
        raw = (getattr(asset, attr) or "").strip()[:128]
        if not raw:
            continue
        row, _ = model_cls.objects.get_or_create(name=raw, defaults={"is_active": True})
        if getattr(asset, f"{field}_id") != row.id:
            setattr(asset, field, row)
            changed.append(field)
    if changed:
        asset.save(update_fields=[*changed, "updated_at"])


def user_nft_to_api_dict(row: UserNft, *, viewer: User | None = None) -> dict[str, Any]:
    asset = row.asset
    slug = asset.slug
    preview = f"/api/nfts/{slug}/preview-image"
    large = f"{preview}?size=large"
    lottie = f"/api/nfts/{slug}/lottie.json"
    owner_id = row.owner_id
    is_owner = bool(viewer and owner_id and viewer.id == owner_id)
    return {
        "id": slug,
        "slug": slug,
        "address": slug,
        "num": int(asset.num or 0),
        "title": asset.title or "",
        "name": asset.display_name(),
        "collection_name": asset.collection_name or asset.title or "",
        "collection": asset.collection_name or asset.title or "",
        "model": asset.model or "",
        "backdrop": asset.backdrop or "",
        "symbol": asset.symbol or "",
        "telegram_url": asset.telegram_url or f"https://t.me/nft/{slug}",
        "preview_url": preview,
        "thumb_url": preview,
        "large_preview_url": large,
        "animated_url": lottie,
        "is_animated": True,
        "status": row.status,
        "list_price_stars": int(row.list_price_stars or 0),
        "stars_price": int(row.list_price_stars or 0) if row.status == UserNft.STATUS_LISTED else 0,
        # Never leak seller id to other marketplace viewers.
        "owner_id": owner_id if is_owner else None,
        "is_owner": is_owner,
        "listed_at": row.listed_at.isoformat() if row.listed_at else None,
        "deposited_at": row.deposited_at.isoformat() if row.deposited_at else None,
        "purchase_available": row.status == UserNft.STATUS_LISTED and not is_owner and not row.is_frozen,
        "is_frozen": bool(row.is_frozen) if is_owner else False,
    }


def listed_user_nfts_qs() -> QuerySet[UserNft]:
    return (
        UserNft.objects.select_related(
            "asset",
            "asset__collection_ref",
            "asset__model_ref",
            "asset__backdrop_ref",
            "asset__symbol_ref",
        )
        .filter(status=UserNft.STATUS_LISTED, is_frozen=False)
        .order_by("-listed_at", "-updated_at")
    )


def get_marketplace_listed_nft(slug: str) -> UserNft:
    """Public marketplace detail — only actively listed rows.

    Unlisted / custody / withdrawn NFTs must 404 for everyone (including when
    the asset exists). Owners use ``/inventory/{slug}`` instead.
    """
    from .exceptions import ClientError

    key = str(slug or "").strip()
    if not key:
        raise ClientError("NFT_UNAVAILABLE", "NFT not found", 404)
    row = listed_user_nfts_qs().filter(asset__slug=key).first()
    if row is None:
        raise ClientError("NFT_UNAVAILABLE", "NFT not found", 404)
    return row


def inventory_qs_for_user(user: User) -> QuerySet[UserNft]:
    return (
        UserNft.objects.select_related(
            "asset",
            "asset__collection_ref",
            "asset__model_ref",
            "asset__backdrop_ref",
            "asset__symbol_ref",
        )
        .filter(owner=user)
        .exclude(status__in=[UserNft.STATUS_WITHDRAWN])
        .order_by("-updated_at")
    )


def apply_user_nft_filters(
    qs: QuerySet[UserNft],
    *,
    q: str = "",
    collection: str = "",
    model: str = "",
    backdrop: str = "",
    symbol: str = "",
) -> QuerySet[UserNft]:
    collections = [value.strip() for value in (collection or "").split(",") if value.strip()]
    models = [value.strip() for value in (model or "").split(",") if value.strip()]
    backdrops = [value.strip() for value in (backdrop or "").split(",") if value.strip()]
    symbols = [value.strip() for value in (symbol or "").split(",") if value.strip()]
    if collections:
        qs = qs.filter(
            Q(asset__collection_name__in=collections)
            | Q(asset__collection_ref__name__in=collections)
            | Q(asset__title__in=collections)
        )
    if models:
        qs = qs.filter(Q(asset__model__in=models) | Q(asset__model_ref__name__in=models))
    if backdrops:
        qs = qs.filter(
            Q(asset__backdrop__in=backdrops) | Q(asset__backdrop_ref__name__in=backdrops)
        )
    if symbols:
        qs = qs.filter(Q(asset__symbol__in=symbols) | Q(asset__symbol_ref__name__in=symbols))
    q = (q or "").strip()
    if q:
        qs = qs.filter(
            Q(asset__slug__icontains=q)
            | Q(asset__title__icontains=q)
            | Q(asset__collection_name__icontains=q)
            | Q(asset__model__icontains=q)
            | Q(asset__backdrop__icontains=q)
            | Q(asset__symbol__icontains=q)
        )
    return qs


def facets_from_qs(qs: QuerySet[UserNft]) -> dict[str, Any]:
    collections: dict[str, str] = {}
    models: set[str] = set()
    backdrops: set[str] = set()
    symbols: set[str] = set()
    # Re-query by pk so we don't inherit nested select_related from list/detail qs
    # (only + asset__collection_ref select_related triggers FieldError).
    facet_qs = (
        UserNft.objects.filter(pk__in=qs.values("pk"))
        .only(
            "asset_id",
            "asset__collection_name",
            "asset__title",
            "asset__model",
            "asset__backdrop",
            "asset__symbol",
            "asset__slug",
        )
        .select_related("asset")
    )
    for row in facet_qs:
        asset = row.asset
        name = (asset.collection_name or asset.title or "").strip()
        if name:
            collections[name] = name
        if asset.model:
            models.add(asset.model.strip())
        if asset.backdrop:
            backdrops.add(asset.backdrop.strip())
        if asset.symbol:
            symbols.add(asset.symbol.strip())
    return {
        "collections": [{"address": k, "name": v} for k, v in sorted(collections.items())],
        "models": sorted(models),
        "backdrops": sorted(backdrops),
        "symbols": sorted(symbols),
    }


@transaction.atomic
def ingest_custody_gift(
    *,
    slug: str,
    from_telegram_id: int | None = None,
    custody_msg_id: int | None = None,
    raw: dict[str, Any] | None = None,
) -> UserNft | None:
    """Create ownership for a newly seen custody gift. Never re-attributes existing owners."""
    key = (slug or "").strip()
    if not key:
        return None
    raw = dict(raw or {})
    from_id = int(from_telegram_id or raw.get("from_telegram_id") or 0) or None

    asset = (
        NftAsset.objects.select_for_update()
        .filter(slug=key)
        .first()
    )
    if asset is None:
        asset = NftAsset.objects.create(
            slug=key,
            base_gift_id=int(raw.get("base_gift_id") or 0),
            num=int(raw.get("num") or 0),
            title=(raw.get("title") or "")[:256],
            collection_name=(raw.get("collection_name") or raw.get("title") or "")[:256],
            model=(raw.get("model") or "")[:128],
            backdrop=(raw.get("backdrop") or "")[:128],
            symbol=(raw.get("symbol") or "")[:128],
            telegram_url=(raw.get("telegram_url") or f"https://t.me/nft/{key}")[:200],
            custody_msg_id=custody_msg_id or raw.get("custody_msg_id"),
            raw_json=raw,
        )
        _link_facets(asset)
        ownership = None
    else:
        ownership = (
            UserNft.objects.select_for_update()
            .filter(asset=asset)
            .first()
        )
        # Refresh custody msg id when gift reappears.
        if custody_msg_id and asset.custody_msg_id != custody_msg_id:
            asset.custody_msg_id = custody_msg_id
            asset.save(update_fields=["custody_msg_id", "updated_at"])
        if ownership is not None and ownership.status != UserNft.STATUS_WITHDRAWN:
            # Source of truth is DB ownership — ignore stale from_id.
            if ownership.status == UserNft.STATUS_MISSING:
                ownership.status = (
                    UserNft.STATUS_IN_INVENTORY
                    if ownership.owner_id
                    else UserNft.STATUS_PENDING_CLAIM
                )
                ownership.save(update_fields=["status", "updated_at"])
                record_nft_event(
                    ownership.owner,
                    slug=key,
                    kind=UserNftEvent.KIND_DEPOSITED,
                    asset=asset,
                )
                _publish_inventory(ownership.owner_id, slug=key, status=ownership.status)
            return ownership
        # Withdrawn (or no row): allow re-deposit onto the same OneToOne row.

    owner = None
    status = UserNft.STATUS_PENDING_CLAIM
    if from_id:
        owner = User.objects.filter(telegram_id=from_id).first()
        if owner:
            status = UserNft.STATUS_IN_INVENTORY

    now = timezone.now()
    if ownership is not None:
        ownership.owner = owner
        ownership.status = status
        ownership.deposited_from_telegram_id = from_id
        ownership.deposited_at = now
        ownership.withdrawn_at = None
        ownership.list_price_stars = 0
        ownership.listed_at = None
        ownership.reserved_order = None
        ownership.pre_reserve_status = ""
        meta = dict(ownership.metadata or {})
        meta["redeposit_at"] = now.isoformat()
        ownership.metadata = meta
        ownership.save(
            update_fields=[
                "owner",
                "status",
                "deposited_from_telegram_id",
                "deposited_at",
                "withdrawn_at",
                "list_price_stars",
                "listed_at",
                "reserved_order",
                "pre_reserve_status",
                "metadata",
                "updated_at",
            ]
        )
        record_nft_event(owner, slug=key, kind=UserNftEvent.KIND_DEPOSITED, asset=asset)
        _publish_inventory(owner.id if owner else None, slug=key, status=status)
        return ownership

    row = UserNft.objects.create(
        asset=asset,
        owner=owner,
        status=status,
        deposited_from_telegram_id=from_id,
        deposited_at=now,
        metadata={"ingest": "custody"},
    )
    record_nft_event(owner, slug=key, kind=UserNftEvent.KIND_DEPOSITED, asset=asset)
    _publish_inventory(owner.id if owner else None, slug=key, status=status)
    return row


@transaction.atomic
def claim_pending_nfts_for_user(user: User) -> int:
    """Attach pending_claim rows deposited by this Telegram user."""
    tid = int(user.telegram_id or 0)
    if tid <= 0:
        return 0
    rows = list(
        UserNft.objects.select_for_update()
        .filter(
            status=UserNft.STATUS_PENDING_CLAIM,
            deposited_from_telegram_id=tid,
            owner__isnull=True,
        )
        .select_related("asset")
    )
    if not rows:
        return 0
    now = timezone.now()
    for row in rows:
        row.owner = user
        row.status = UserNft.STATUS_IN_INVENTORY
        row.save(update_fields=["owner", "status", "updated_at"])
        record_nft_event(
            user,
            slug=row.asset.slug,
            kind=UserNftEvent.KIND_CLAIMED,
            asset=row.asset,
        )
        _publish_inventory(user.id, slug=row.asset.slug, status=row.status)
    logger.info("nft_claim_attached user=%s count=%s", user.id, len(rows))
    return len(rows)


def reconcile_nft_custody() -> dict[str, Any]:
    """Scan custody account gifts; ingest unknowns; mark missing owned gifts."""
    if not nft_inventory_enabled():
        return {"ok": True, "skipped": True, "reason": "disabled"}
    from .telethon_custody import list_custody_unique_gifts

    try:
        live = list_custody_unique_gifts()
    except ClientError as exc:
        return {"ok": False, "code": exc.code, "error": exc.client_message}
    except Exception as exc:  # noqa: BLE001
        logger.exception("nft_custody_reconcile_list_failed")
        return {"ok": False, "error": str(exc)[:200]}

    live_by_slug = {str(r["slug"]): r for r in live if r.get("slug")}
    ingested = 0
    for slug, row in live_by_slug.items():
        before = UserNft.objects.filter(asset__slug=slug).exclude(
            status=UserNft.STATUS_WITHDRAWN
        ).exists()
        ingest_custody_gift(
            slug=slug,
            from_telegram_id=row.get("from_telegram_id"),
            custody_msg_id=row.get("custody_msg_id"),
            raw=row,
        )
        if not before:
            ingested += 1

    missing = 0
    owned = (
        UserNft.objects.select_related("asset")
        .filter(
            status__in=[
                UserNft.STATUS_IN_INVENTORY,
                UserNft.STATUS_LISTED,
                # RESERVED stays listed-for-sale mid-checkout — never mark missing.
                UserNft.STATUS_PENDING_CLAIM,
                UserNft.STATUS_WITHDRAWING,
            ]
        )
        .exclude(asset__slug="")
    )
    for row in owned:
        slug = row.asset.slug
        if slug in live_by_slug:
            continue
        with transaction.atomic():
            locked = UserNft.objects.select_for_update().filter(pk=row.pk).first()
            if not locked or locked.status in {
                UserNft.STATUS_WITHDRAWN,
                UserNft.STATUS_MISSING,
                UserNft.STATUS_RESERVED,
                UserNft.STATUS_WITHDRAWING,
            }:
                continue
            locked.status = UserNft.STATUS_MISSING
            meta = dict(locked.metadata or {})
            meta["missing_at"] = timezone.now().isoformat()
            locked.metadata = meta
            locked.save(update_fields=["status", "metadata", "updated_at"])
            missing += 1
            if locked.owner_id:
                record_nft_event(
                    locked.owner,
                    slug=slug,
                    kind=UserNftEvent.KIND_MISSING,
                    asset=locked.asset,
                    payload={"status": "failed"},
                )
            _publish_inventory(locked.owner_id, slug=slug, status=locked.status)
            try:
                from .ops_alerts import enqueue_ops_alert

                enqueue_ops_alert(f"NFT missing from custody: {slug}")
            except Exception:  # noqa: BLE001
                logger.warning("nft_missing_ops_alert_failed slug=%s", slug)

    return {
        "ok": True,
        "live": len(live_by_slug),
        "ingested": ingested,
        "missing": missing,
    }


def _require_owner_row(user: User, slug: str) -> UserNft:
    from .nft_inventory_admin import assert_nft_row_mutable, assert_user_nft_ops_allowed

    assert_user_nft_ops_allowed(user)
    key = (slug or "").strip()
    row = (
        UserNft.objects.select_for_update()
        .select_related("asset", "owner")
        .filter(asset__slug=key, owner=user)
        .exclude(status=UserNft.STATUS_WITHDRAWN)
        .first()
    )
    if not row:
        raise ClientError("NFT_NOT_OWNED", "You do not own this NFT", 403)
    assert_nft_row_mutable(row)
    return row


def cancel_pending_orders_for_slug(slug: str, *, reason: str = "nft_unavailable") -> int:
    """Cancel buyer pending orders that reference this NFT slug."""
    key = (slug or "").strip()
    if not key:
        return 0
    pending = list(
        BuyOrder.objects.select_for_update(of=("self",))
        .filter(status=BuyOrder.STATUS_PENDING_PAYMENT)
        .filter(
            Q(metadata__nft_slug=key)
            | Q(stonfi_raw__nft__slug=key)
        )
    )
    cancelled = 0
    for order in pending:
        from .services import _cancel_pending_order_locked

        meta = dict(order.metadata or {})
        meta["cancel_reason"] = reason
        order.metadata = meta
        order.save(update_fields=["metadata", "updated_at"])
        _cancel_pending_order_locked(order)
        cancelled += 1
    return cancelled


@transaction.atomic
def list_user_nft(user: User, slug: str, *, price_stars: int) -> UserNft:
    assert_nft_inventory_enabled()
    row = _require_owner_row(user, slug)
    if row.status not in {UserNft.STATUS_IN_INVENTORY, UserNft.STATUS_LISTED}:
        raise ClientError("NFT_NOT_LISTABLE", "NFT cannot be listed in its current state", 409)
    price = assert_valid_list_price(price_stars)
    row.status = UserNft.STATUS_LISTED
    row.list_price_stars = price
    row.listed_at = timezone.now()
    row.save(update_fields=["status", "list_price_stars", "listed_at", "updated_at"])
    record_nft_event(
        user,
        slug=row.asset.slug,
        kind=UserNftEvent.KIND_LISTED,
        asset=row.asset,
        payload={"price_stars": price},
    )
    _publish_inventory(user.id, slug=row.asset.slug, status=row.status)
    return row


@transaction.atomic
def unlist_user_nft(user: User, slug: str) -> UserNft:
    assert_nft_inventory_enabled()
    row = _require_owner_row(user, slug)
    if row.status == UserNft.STATUS_RESERVED:
        raise ClientError("NFT_RESERVED", "NFT is reserved by a buyer checkout", 409)
    if row.status not in {UserNft.STATUS_LISTED, UserNft.STATUS_IN_INVENTORY}:
        raise ClientError("NFT_NOT_LISTED", "NFT is not listed", 409)
    key = row.asset.slug
    row.status = UserNft.STATUS_IN_INVENTORY
    row.save(update_fields=["status", "updated_at"])
    record_nft_event(user, slug=key, kind=UserNftEvent.KIND_UNLISTED, asset=row.asset)
    cancel_pending_orders_for_slug(key, reason="nft_unavailable")
    _publish_inventory(user.id, slug=key, status=row.status)
    return row


@transaction.atomic
def update_list_price(user: User, slug: str, *, price_stars: int) -> UserNft:
    assert_nft_inventory_enabled()
    row = _require_owner_row(user, slug)
    if row.status != UserNft.STATUS_LISTED:
        raise ClientError("NFT_NOT_LISTED", "NFT is not listed", 409)
    price = assert_valid_list_price(price_stars)
    old_price = int(row.list_price_stars or 0)
    row.list_price_stars = price
    row.save(update_fields=["list_price_stars", "updated_at"])
    record_nft_event(
        user,
        slug=row.asset.slug,
        kind=UserNftEvent.KIND_PRICE_CHANGED,
        asset=row.asset,
        payload={"old_price_stars": old_price, "new_price_stars": price},
    )
    _publish_inventory(user.id, slug=row.asset.slug, status=row.status)
    return row


@transaction.atomic
def withdraw_user_nft(
    user: User, slug: str, *, recipient: str = "", client_fingerprint: dict | None = None
) -> UserNft:
    """Send custody gift to Telegram user.

    Network I/O (recipient resolve, custody scan, Telethon transfer) runs
    *outside* ``select_for_update`` so reserve/unlist are not blocked.
    """
    assert_nft_inventory_enabled()
    handle = (recipient or "").strip().lstrip("@").lower()
    if not handle:
        raise ClientError("INVALID_RECIPIENT", "Recipient username is required", 400)

    from .risk.fingerprint import (
        KIND_NFT_WITHDRAW,
        attach_to_metadata,
        persist_action_snapshot,
    )
    from .risk.constants import DECISION_DELAY, DECISION_HOLD, DECISION_REJECT, LEVEL_BLOCKED
    from .risk.freeze import activate_account_risk_hold
    from .risk.gates import gate_nft_withdraw, mark_risk_hold_inherited

    decision = gate_nft_withdraw(user=user, fingerprint=client_fingerprint)
    # Hold THIS NFT withdraw when risky; arm account only for emergency/multi-signal.
    if decision is not None and (
        decision.decision in {DECISION_HOLD, DECISION_REJECT}
        or decision.risk_level == LEVEL_BLOCKED
        or (
            decision.decision == DECISION_DELAY
            and set(decision.reason_codes or ()) & {"LIMIT_THROTTLE"}
        )
    ):
        row = _require_owner_row(user, slug)
        if client_fingerprint:
            attach_to_metadata(row, client_fingerprint)
            persist_action_snapshot(
                user=user,
                kind=KIND_NFT_WITHDRAW,
                snapshot=client_fingerprint,
                subject=row,
            )
        mark_risk_hold_inherited(row)
        arm = bool(getattr(decision, "arm_account_hold", False)) or decision.risk_level == LEVEL_BLOCKED
        if arm:
            activate_account_risk_hold(
                user,
                code="RISK_HOLD",
                reason=decision.reason or "NFT withdraw held for review",
                alert=False,
            )
        try:
            from .ops_alerts import enqueue_risk_review_alert

            enqueue_risk_review_alert(
                user=user,
                event=f"nft_held:{slug}",
                code="RISK_HOLD",
                reason=decision.reason or "NFT withdraw held for review",
                headline="🛡️ NFT withdraw held",
                extra_lines=[
                    f"NFT: {slug}",
                    f"Recipient: @{handle.lstrip('@')}" if handle else "Recipient: —",
                    (
                        "Account risk hold armed. Gift not sent — clear-hold in admin."
                        if arm
                        else "This NFT withdraw only — other money ops still allowed."
                    ),
                ],
            )
        except Exception:  # noqa: BLE001
            logger.exception("nft_hold_alert_failed slug=%s user=%s", slug, getattr(user, "id", None))
        raise ClientError(
            "RISK_REVIEW",
            "Withdrawal is under additional review",
            409,
        )

    from .telethon_gifts import resolve_gift_recipient

    info = resolve_gift_recipient(handle)
    tid = int(info.get("telegram_id") or 0)
    dest_username = str(info.get("username") or handle).lstrip("@").lower()
    if tid <= 0:
        raise ClientError("INVALID_RECIPIENT", "Telegram user not found", 400)

    fee_stars = effective_nft_withdraw_fee_stars()

    with transaction.atomic():
        row = _require_owner_row(user, slug)
        if row.status == UserNft.STATUS_RESERVED:
            raise ClientError("NFT_RESERVED", "NFT is reserved by a buyer checkout", 409)
        if row.status == UserNft.STATUS_WITHDRAWING:
            raise ClientError("NFT_WITHDRAW_IN_PROGRESS", "Withdrawal already in progress", 409)
        if row.status not in {
            UserNft.STATUS_IN_INVENTORY,
            UserNft.STATUS_LISTED,
            UserNft.STATUS_MISSING,
        }:
            raise ClientError("NFT_NOT_WITHDRAWABLE", "NFT cannot be withdrawn", 409)

        key = row.asset.slug
        prev_status = row.status
        msg_id = int(row.asset.custody_msg_id or 0)
        if row.status == UserNft.STATUS_LISTED:
            cancel_pending_orders_for_slug(key, reason="nft_unavailable")
        row.status = UserNft.STATUS_WITHDRAWING
        row.list_price_stars = 0
        meta = dict(row.metadata or {})
        attempt = int(meta.get("withdraw_attempt") or 0) + 1
        meta["withdraw_attempt"] = attempt
        meta["withdraw_prev_status"] = prev_status
        meta["withdraw_recipient"] = dest_username
        meta["withdraw_telegram_id"] = tid
        meta["withdraw_fee_stars"] = fee_stars
        row.metadata = meta
        row.save(update_fields=["status", "list_price_stars", "metadata", "updated_at"])
        if client_fingerprint:
            attach_to_metadata(row, client_fingerprint)
            persist_action_snapshot(
                user=user,
                kind=KIND_NFT_WITHDRAW,
                snapshot=client_fingerprint,
                subject=row,
            )
        asset_id = row.asset_id
        ownership_id = row.pk

        if fee_stars > 0:
            from .rewards import apply_reward_ledger_entry

            apply_reward_ledger_entry(
                user=user,
                entry_type=RewardLedgerEntry.DEBIT,
                amount=Decimal(fee_stars),
                reason=RewardLedgerEntry.REASON_NFT_WITHDRAW_FEE,
                idempotency_key=f"nft_withdraw_fee:{ownership_id}:{attempt}",
                metadata={"slug": key, "ownership_id": str(ownership_id), "attempt": attempt},
            )
            meta["withdraw_fee_debited"] = True
            row.metadata = meta
            row.save(update_fields=["metadata", "updated_at"])

    if msg_id <= 0:
        from .telethon_custody import list_custody_unique_gifts

        for gift in list_custody_unique_gifts():
            if gift.get("slug") == key and gift.get("custody_msg_id"):
                msg_id = int(gift["custody_msg_id"])
                with transaction.atomic():
                    from .models import NftAsset

                    asset = NftAsset.objects.select_for_update().filter(pk=asset_id).first()
                    if asset:
                        asset.custody_msg_id = msg_id
                        asset.save(update_fields=["custody_msg_id", "updated_at"])
                break

    if msg_id <= 0:
        _restore_withdraw_claim(ownership_id)
        raise ClientError("NFT_CUSTODY_MSG_MISSING", "Gift not found on custody account", 409)

    from .telethon_custody import transfer_custody_gift_to_user

    try:
        transfer_custody_gift_to_user(msg_id=msg_id, to_telegram_id=tid)
    except Exception:
        _restore_withdraw_claim(ownership_id)
        raise

    with transaction.atomic():
        row = (
            UserNft.objects.select_for_update()
            .select_related("asset")
            .filter(pk=ownership_id)
            .first()
        )
        if not row:
            raise ClientError("NFT_NOT_OWNED", "You do not own this NFT", 403)
        meta = dict(row.metadata or {})
        if row.status != UserNft.STATUS_WITHDRAWING:
            # Reconcile may mark missing while Telethon transfer is in flight — recover.
            if (
                row.status == UserNft.STATUS_MISSING
                and meta.get("withdraw_attempt")
                and meta.get("withdraw_telegram_id")
            ):
                row.status = UserNft.STATUS_WITHDRAWING
                row.save(update_fields=["status", "updated_at"])
            elif row.status == UserNft.STATUS_WITHDRAWN:
                return row
            else:
                raise ClientError("NFT_WITHDRAW_IN_PROGRESS", "Withdrawal state lost", 409)
        row.status = UserNft.STATUS_WITHDRAWN
        row.withdrawn_at = timezone.now()
        row.reserved_order = None
        row.list_price_stars = 0
        meta.pop("withdraw_prev_status", None)
        row.metadata = meta
        row.save(
            update_fields=[
                "status",
                "withdrawn_at",
                "reserved_order",
                "list_price_stars",
                "metadata",
                "updated_at",
            ]
        )
        record_nft_event(
            user,
            slug=key,
            kind=UserNftEvent.KIND_WITHDRAWN,
            asset=row.asset,
            payload={"recipient": dest_username, "telegram_id": tid},
        )
        _publish_inventory(user.id, slug=key, status=row.status)
        return row


def _restore_withdraw_claim(ownership_id) -> None:
    """Roll withdrawing status back after a failed Telethon transfer."""
    try:
        with transaction.atomic():
            row = (
                UserNft.objects.select_for_update()
                .select_related("asset", "owner")
                .filter(pk=ownership_id)
                .first()
            )
            if not row or row.status != UserNft.STATUS_WITHDRAWING:
                return
            meta = dict(row.metadata or {})
            prev = str(meta.pop("withdraw_prev_status", "") or "").strip()
            if prev not in {
                UserNft.STATUS_IN_INVENTORY,
                UserNft.STATUS_LISTED,
                UserNft.STATUS_MISSING,
            }:
                prev = UserNft.STATUS_IN_INVENTORY
            fee_stars = int(meta.pop("withdraw_fee_stars", 0) or 0)
            attempt = int(meta.pop("withdraw_attempt", 0) or 0)
            fee_debited = bool(meta.pop("withdraw_fee_debited", False))
            row.status = prev
            row.metadata = meta
            row.save(update_fields=["status", "metadata", "updated_at"])
            if fee_debited and fee_stars > 0 and attempt > 0:
                from .rewards import apply_reward_ledger_entry

                apply_reward_ledger_entry(
                    user=row.owner,
                    entry_type=RewardLedgerEntry.CREDIT,
                    amount=Decimal(fee_stars),
                    reason=RewardLedgerEntry.REASON_NFT_WITHDRAW_FEE_REFUND,
                    idempotency_key=f"nft_withdraw_fee_refund:{ownership_id}:{attempt}",
                    metadata={
                        "slug": row.asset.slug,
                        "ownership_id": str(ownership_id),
                        "attempt": attempt,
                    },
                )
            _publish_inventory(row.owner_id, slug=row.asset.slug, status=row.status)
    except Exception:  # noqa: BLE001
        logger.exception("nft_withdraw_restore_failed ownership=%s", ownership_id)


@transaction.atomic
def reserve_listed_nft(
    *,
    slug: str,
    order: BuyOrder,
    expected_price_stars: int | None = None,
) -> UserNft:
    """Lock a listed NFT for checkout. Raises NFT_UNAVAILABLE on race."""
    key = (slug or "").strip()
    row = (
        UserNft.objects.select_for_update()
        .select_related("asset")
        .filter(asset__slug=key, status=UserNft.STATUS_LISTED)
        .first()
    )
    if not row:
        raise ClientError("NFT_UNAVAILABLE", "This NFT is no longer for sale", 409)
    if row.is_frozen:
        raise ClientError("NFT_UNAVAILABLE", "This NFT is no longer for sale", 409)
    if row.owner_id and row.owner_id == order.user_id:
        raise ClientError("NFT_OWNED_BY_BUYER", "You already own this NFT", 400)
    live_price = int(row.list_price_stars or 0)
    if expected_price_stars is not None and live_price != int(expected_price_stars):
        raise ClientError(
            "NFT_PRICE_CHANGED",
            "This NFT price changed — refresh and try again",
            409,
        )
    if live_price <= 0:
        raise ClientError("NFT_UNAVAILABLE", "This NFT is no longer for sale", 409)
    row.pre_reserve_status = UserNft.STATUS_LISTED
    row.status = UserNft.STATUS_RESERVED
    row.reserved_order = order
    row.save(
        update_fields=["pre_reserve_status", "status", "reserved_order", "updated_at"]
    )
    _publish_inventory(row.owner_id, slug=key, status=row.status)
    return row


@transaction.atomic
def release_nft_reservation(*, order: BuyOrder, restore: bool = True) -> None:
    """Restore listed/inventory after cancel/expire/fail for this order's reservation.

    No-ops when ownership already moved to the buyer (sale settled).
    Raises on unexpected DB errors so callers do not silently leave orphans.
    """
    row = (
        UserNft.objects.select_for_update()
        .select_related("asset")
        .filter(reserved_order=order)
        .first()
    )
    if not row:
        return
    # Sale already moved ownership — clear stale reservation pointer only.
    if row.owner_id == order.user_id and row.status == UserNft.STATUS_IN_INVENTORY:
        row.reserved_order = None
        row.pre_reserve_status = ""
        row.save(update_fields=["reserved_order", "pre_reserve_status", "updated_at"])
        return
    if not restore:
        row.reserved_order = None
        row.save(update_fields=["reserved_order", "updated_at"])
        return
    prev = (row.pre_reserve_status or UserNft.STATUS_LISTED).strip()
    if prev not in {UserNft.STATUS_LISTED, UserNft.STATUS_IN_INVENTORY}:
        prev = UserNft.STATUS_LISTED
    row.status = prev
    row.reserved_order = None
    row.pre_reserve_status = ""
    row.save(
        update_fields=[
            "status",
            "reserved_order",
            "pre_reserve_status",
            "updated_at",
        ]
    )
    _publish_inventory(row.owner_id, slug=row.asset.slug, status=row.status)


def inventory_nft_sale_settled(*, order: BuyOrder, slug: str = "") -> bool:
    """True when buyer already owns the NFT and seller sale credit exists."""
    key = (slug or "").strip()
    if not key:
        meta = order.metadata or {}
        snap = (order.stonfi_raw or {}).get("nft") or {}
        key = str(snap.get("slug") or meta.get("nft_slug") or "").strip()
    if not key:
        return False
    row = (
        UserNft.objects.select_related("asset")
        .filter(asset__slug=key, owner_id=order.user_id, status=UserNft.STATUS_IN_INVENTORY)
        .first()
    )
    if not row:
        return False
    return RewardLedgerEntry.objects.filter(idempotency_key=f"nft_sale:{order.id}").exists()


@transaction.atomic
def fulfill_inventory_nft_transfer(*, order: BuyOrder) -> dict[str, Any]:
    """Move ownership to buyer; custody stays on platform (no Telethon resale).

    Idempotent: safe to retry after partial success (ownership + seller credit).
    Requires an active reservation for this order (no bare LISTED fulfill).
    """
    meta = order.metadata or {}
    snap = (order.stonfi_raw or {}).get("nft") or {}
    slug = str(snap.get("slug") or meta.get("nft_slug") or "").strip()
    if not slug:
        raise ClientError("NFT_SNAPSHOT_INVALID", "Order is missing NFT snapshot", 400)

    row = (
        UserNft.objects.select_for_update()
        .select_related("asset")
        .filter(asset__slug=slug)
        .first()
    )
    if not row:
        raise ClientError("NFT_UNAVAILABLE", "NFT ownership row missing", 409)

    price_stars = int(
        meta.get("list_price_stars")
        or snap.get("list_price_stars")
        or snap.get("stars_price")
        or order.amount_crypto
        or 0
    )
    if price_stars <= 0:
        raise ClientError("NFT_SNAPSHOT_INVALID", "Order is missing NFT sale price", 400)

    # Already settled (crash/retry after ownership move).
    if (
        row.owner_id == order.user_id
        and row.status == UserNft.STATUS_IN_INVENTORY
        and RewardLedgerEntry.objects.filter(idempotency_key=f"nft_sale:{order.id}").exists()
    ):
        return {"ok": True, "slug": slug, "mode": "inventory", "idempotent": True}

    if row.reserved_order_id != order.id:
        raise ClientError("NFT_UNAVAILABLE", "NFT is not reserved for this order", 409)
    if row.status != UserNft.STATUS_RESERVED:
        raise ClientError("NFT_UNAVAILABLE", "NFT is not available for transfer", 409)

    seller_id = row.owner_id
    seller = row.owner
    row.owner = order.user
    row.status = UserNft.STATUS_IN_INVENTORY
    row.reserved_order = None
    row.pre_reserve_status = ""
    row.listed_at = None
    row.list_price_stars = 0
    row.save(
        update_fields=[
            "owner",
            "status",
            "reserved_order",
            "pre_reserve_status",
            "listed_at",
            "list_price_stars",
            "updated_at",
        ]
    )
    if seller:
        from .rewards import apply_reward_ledger_entry

        fee_stars = compute_nft_sale_fee_stars(price_stars)
        net_stars = price_stars - fee_stars
        apply_reward_ledger_entry(
            user=seller,
            entry_type=RewardLedgerEntry.CREDIT,
            amount=Decimal(net_stars),
            reason=RewardLedgerEntry.REASON_NFT_SALE,
            idempotency_key=f"nft_sale:{order.id}",
            metadata={
                "slug": slug,
                "buyer_id": order.user_id,
                "order_id": str(order.id),
                "gross_stars": price_stars,
                "fee_stars": fee_stars,
                "net_stars": net_stars,
            },
        )
        record_nft_event(
            seller,
            slug=slug,
            kind=UserNftEvent.KIND_SOLD,
            asset=row.asset,
            payload={
                "price_stars": price_stars,
                "fee_stars": fee_stars,
                "net_stars": net_stars,
                "buyer_id": order.user_id,
                "order_id": str(order.id),
                "order_number": int(order.number or 0) or None,
            },
        )
        _publish_inventory(seller_id, slug=slug, status="sold")
    record_nft_event(
        order.user,
        slug=slug,
        kind=UserNftEvent.KIND_BOUGHT,
        asset=row.asset,
        payload={
            "price_stars": price_stars,
            "seller_id": seller_id,
            "order_id": str(order.id),
            "order_number": int(order.number or 0) or None,
        },
    )
    _publish_inventory(order.user_id, slug=slug, status=row.status)
    return {"ok": True, "slug": slug, "mode": "inventory"}


def debit_buyer_for_inventory_nft(*, order: BuyOrder, price_stars: int) -> None:
    """Debit buyer Stars for inventory marketplace purchase (idempotent)."""
    from .rewards import apply_reward_ledger_entry

    amount = Decimal(int(price_stars))
    if amount <= 0:
        raise ClientError("NFT_SNAPSHOT_INVALID", "Order is missing NFT sale price", 400)
    apply_reward_ledger_entry(
        user=order.user,
        entry_type=RewardLedgerEntry.DEBIT,
        amount=amount,
        reason=RewardLedgerEntry.REASON_ORDER_NFT,
        idempotency_key=f"order_nft:{order.id}",
        metadata={
            "slug": str((order.metadata or {}).get("nft_slug") or ""),
            "order_id": str(order.id),
            "price_stars": int(price_stars),
        },
    )


def settle_inventory_nft_stars_purchase(*, order: BuyOrder) -> dict[str, Any]:
    """Reserve → debit buyer Stars → transfer ownership → credit seller.

    Must run inside the caller's atomic block (typically ``create_buy_order``).
    """
    meta = order.metadata if isinstance(order.metadata, dict) else {}
    slug = str(meta.get("nft_slug") or "").strip()
    price_stars = int(
        meta.get("list_price_stars") or meta.get("stars_price") or order.amount_crypto or 0
    )
    reserve_listed_nft(slug=slug, order=order, expected_price_stars=price_stars)
    debit_buyer_for_inventory_nft(order=order, price_stars=price_stars)
    return fulfill_inventory_nft_transfer(order=order)


def build_inventory_nft_quote_snapshot(slug: str) -> dict[str, Any]:
    """Load listed UserNft for quote/checkout (inventory marketplace mode)."""
    key = (slug or "").strip()
    row = (
        UserNft.objects.select_related("asset")
        .filter(asset__slug=key, status=UserNft.STATUS_LISTED)
        .first()
    )
    if not row:
        raise ClientError("NFT_NOT_FOR_SALE", "This NFT is no longer for sale", 409)
    price = int(row.list_price_stars or 0)
    if price <= 0:
        raise ClientError("NFT_NOT_FOR_SALE", "This NFT is no longer for sale", 409)
    asset = row.asset
    preview = f"/api/nfts/{key}/preview-image"
    return {
        "slug": key,
        "num": int(asset.num or 0),
        "title": asset.title or "",
        "collection_name": asset.collection_name or "",
        "name": asset.display_name(),
        "model": asset.model or "",
        "backdrop": asset.backdrop or "",
        "symbol": asset.symbol or "",
        "stars_price": price,
        "list_price_stars": price,
        "telegram_url": asset.telegram_url or f"https://t.me/nft/{key}",
        "preview_url": preview,
        "thumb_url": preview,
        "animated_url": f"/api/nfts/{key}/lottie.json",
        "is_animated": True,
        "inventory": True,
        "pay_with_stars": True,
    }
