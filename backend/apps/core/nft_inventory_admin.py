"""Manual NFT inventory operations for Django admin (support / recovery)."""

from __future__ import annotations

import logging
from typing import Any

from django.db import transaction
from django.utils import timezone

from .exceptions import ClientError
from .models import NftAsset, User, UserNft, UserNftEvent

logger = logging.getLogger(__name__)


def user_nft_ops_blocked(user: User | None) -> bool:
    return bool(user and getattr(user, "nft_inventory_frozen", False))


def user_reward_balance_frozen(user: User | None) -> bool:
    return bool(user and getattr(user, "reward_balance_frozen", False))


def assert_user_nft_ops_allowed(user: User) -> None:
    if bool(getattr(user, "money_ops_frozen", False)):
        raise ClientError(
            "ACCOUNT_FROZEN",
            "Your account is temporarily frozen. Please try again later.",
            409,
        )
    if user_nft_ops_blocked(user):
        raise ClientError("NFT_INVENTORY_FROZEN", "NFT inventory is temporarily frozen", 403)


def assert_nft_row_mutable(row: UserNft) -> None:
    if row.is_frozen:
        raise ClientError("NFT_FROZEN", "This NFT is frozen by support", 403)
    if row.owner_id and user_nft_ops_blocked(row.owner):
        raise ClientError("NFT_INVENTORY_FROZEN", "NFT inventory is temporarily frozen", 403)


def resolve_admin_target_user(raw: str) -> User:
    """Resolve user by telegram id, internal id, or @username."""
    token = (raw or "").strip().lstrip("@")
    if not token:
        raise ClientError("INVALID_USER", "Target user is required", 400)
    if token.isdigit():
        tid = int(token)
        user = User.objects.filter(telegram_id=tid).first()
        if user is None:
            user = User.objects.filter(pk=tid).first()
    else:
        user = User.objects.filter(telegram_username__iexact=token).first()
        if user is None:
            user = User.objects.filter(username__iexact=token).first()
    if user is None:
        raise ClientError("USER_NOT_FOUND", "Target user not found", 404)
    return user


def _stamp_admin(meta: dict[str, Any], *, action: str, admin_username: str, note: str = "") -> dict[str, Any]:
    out = dict(meta or {})
    out[f"admin_{action}"] = timezone.now().isoformat()
    if admin_username:
        out["admin_username"] = admin_username
    if note:
        out["admin_note"] = note[:500]
    return out


def _record_admin_event(
    user: User | None,
    *,
    slug: str,
    kind: str,
    asset: NftAsset | None,
    payload: dict[str, Any],
) -> None:
    from .nft_inventory import record_nft_event

    if user is None:
        return
    record_nft_event(user, slug=slug, kind=kind, asset=asset, payload=payload)


def _publish(row: UserNft) -> None:
    from .nft_inventory import _publish_inventory

    _publish_inventory(row.owner_id, slug=row.asset.slug, status=row.status)


@transaction.atomic
def admin_release_nft_reservation(
    row: UserNft,
    *,
    admin_username: str = "",
    note: str = "",
) -> UserNft:
    from .nft_inventory import cancel_pending_orders_for_slug

    row = UserNft.objects.select_for_update().select_related("asset", "owner").get(pk=row.pk)
    if row.status != UserNft.STATUS_RESERVED:
        raise ClientError("NFT_NOT_RESERVED", "NFT is not reserved", 409)
    slug = row.asset.slug
    prev = (row.pre_reserve_status or UserNft.STATUS_IN_INVENTORY).strip()
    if prev not in {UserNft.STATUS_IN_INVENTORY, UserNft.STATUS_LISTED}:
        prev = UserNft.STATUS_IN_INVENTORY
    row.status = prev
    row.reserved_order = None
    row.pre_reserve_status = ""
    if prev != UserNft.STATUS_LISTED:
        row.list_price_stars = 0
        row.listed_at = None
    row.metadata = _stamp_admin(row.metadata, action="release_reservation", admin_username=admin_username, note=note)
    row.save(
        update_fields=[
            "status",
            "reserved_order",
            "pre_reserve_status",
            "list_price_stars",
            "listed_at",
            "metadata",
            "updated_at",
        ]
    )
    cancel_pending_orders_for_slug(slug, reason="admin_release_reservation")
    _record_admin_event(
        row.owner,
        slug=slug,
        kind=UserNftEvent.KIND_ADMIN_RELEASE,
        asset=row.asset,
        payload={"note": note, "restored_status": row.status},
    )
    _publish(row)
    return row


@transaction.atomic
def admin_force_nft_to_inventory(
    row: UserNft,
    *,
    admin_username: str = "",
    note: str = "",
) -> UserNft:
    from .nft_inventory import cancel_pending_orders_for_slug

    row = UserNft.objects.select_for_update().select_related("asset", "owner").get(pk=row.pk)
    slug = row.asset.slug
    cancel_pending_orders_for_slug(slug, reason="admin_force_inventory")
    row.status = UserNft.STATUS_IN_INVENTORY
    row.reserved_order = None
    row.pre_reserve_status = ""
    row.list_price_stars = 0
    row.listed_at = None
    row.metadata = _stamp_admin(row.metadata, action="force_inventory", admin_username=admin_username, note=note)
    row.save(
        update_fields=[
            "status",
            "reserved_order",
            "pre_reserve_status",
            "list_price_stars",
            "listed_at",
            "metadata",
            "updated_at",
        ]
    )
    _record_admin_event(
        row.owner,
        slug=slug,
        kind=UserNftEvent.KIND_ADMIN_RESTORE,
        asset=row.asset,
        payload={"note": note, "action": "force_inventory"},
    )
    _publish(row)
    return row


@transaction.atomic
def admin_seize_nft(
    row: UserNft,
    *,
    admin_username: str = "",
    note: str = "",
) -> UserNft:
    """Remove NFT from user custody (DB-only). Cancels pending orders / listing."""
    from .nft_inventory import cancel_pending_orders_for_slug

    row = UserNft.objects.select_for_update().select_related("asset", "owner").get(pk=row.pk)
    slug = row.asset.slug
    prev_owner = row.owner
    cancel_pending_orders_for_slug(slug, reason="admin_seize")
    row.owner = None
    row.status = UserNft.STATUS_IN_INVENTORY
    row.reserved_order = None
    row.pre_reserve_status = ""
    row.list_price_stars = 0
    row.listed_at = None
    row.is_frozen = False
    row.metadata = _stamp_admin(
        row.metadata,
        action="seize",
        admin_username=admin_username,
        note=note,
    )
    row.save(
        update_fields=[
            "owner",
            "status",
            "reserved_order",
            "pre_reserve_status",
            "list_price_stars",
            "listed_at",
            "is_frozen",
            "metadata",
            "updated_at",
        ]
    )
    payload = {"note": note, "previous_owner_id": prev_owner.id if prev_owner else None}
    _record_admin_event(prev_owner, slug=slug, kind=UserNftEvent.KIND_ADMIN_SEIZE, asset=row.asset, payload=payload)
    _publish(row)
    return row


@transaction.atomic
def admin_transfer_nft(
    row: UserNft,
    *,
    to_user: User,
    admin_username: str = "",
    note: str = "",
) -> UserNft:
    from .nft_inventory import cancel_pending_orders_for_slug

    row = UserNft.objects.select_for_update().select_related("asset", "owner").get(pk=row.pk)
    if row.status in {UserNft.STATUS_WITHDRAWING, UserNft.STATUS_WITHDRAWN}:
        raise ClientError("NFT_NOT_TRANSFERABLE", "Withdrawn NFT cannot be transferred", 409)
    if row.status == UserNft.STATUS_RESERVED:
        raise ClientError("NFT_RESERVED", "Release reservation before transfer", 409)
    slug = row.asset.slug
    from_owner = row.owner
    cancel_pending_orders_for_slug(slug, reason="admin_transfer")
    row.owner = to_user
    row.status = UserNft.STATUS_IN_INVENTORY
    row.reserved_order = None
    row.pre_reserve_status = ""
    row.list_price_stars = 0
    row.listed_at = None
    row.is_frozen = False
    row.withdrawn_at = None
    row.metadata = _stamp_admin(row.metadata, action="transfer", admin_username=admin_username, note=note)
    row.save(
        update_fields=[
            "owner",
            "status",
            "reserved_order",
            "pre_reserve_status",
            "list_price_stars",
            "listed_at",
            "is_frozen",
            "withdrawn_at",
            "metadata",
            "updated_at",
        ]
    )
    payload = {
        "note": note,
        "from_owner_id": from_owner.id if from_owner else None,
        "to_owner_id": to_user.id,
    }
    _record_admin_event(
        from_owner,
        slug=slug,
        kind=UserNftEvent.KIND_ADMIN_TRANSFER,
        asset=row.asset,
        payload={**payload, "direction": "from"},
    )
    _record_admin_event(
        to_user,
        slug=slug,
        kind=UserNftEvent.KIND_ADMIN_TRANSFER,
        asset=row.asset,
        payload={**payload, "direction": "to"},
    )
    _publish(row)
    return row


@transaction.atomic
def admin_grant_nft_to_user(
    *,
    slug: str,
    to_user: User,
    admin_username: str = "",
    note: str = "",
) -> UserNft:
    """Assign or restore custody NFT ownership (manual recovery)."""
    key = (slug or "").strip()
    if not key:
        raise ClientError("INVALID_SLUG", "NFT slug is required", 400)

    asset, _ = NftAsset.objects.get_or_create(
        slug=key,
        defaults={
            "title": key,
            "telegram_url": f"https://t.me/nft/{key}",
        },
    )
    row = UserNft.objects.select_for_update().filter(asset=asset).first()
    if row is None:
        row = UserNft.objects.create(
            asset=asset,
            owner=to_user,
            status=UserNft.STATUS_IN_INVENTORY,
            metadata=_stamp_admin({}, action="grant", admin_username=admin_username, note=note),
        )
    else:
        if row.status == UserNft.STATUS_WITHDRAWING:
            raise ClientError("NFT_WITHDRAW_IN_PROGRESS", "Withdrawal in progress", 409)
        if row.status == UserNft.STATUS_RESERVED:
            raise ClientError("NFT_RESERVED", "Release reservation before grant", 409)
        if (
            row.owner_id
            and row.owner_id != to_user.id
            and row.status
            not in {UserNft.STATUS_WITHDRAWN, UserNft.STATUS_PENDING_CLAIM}
        ):
            raise ClientError(
                "NFT_OWNED",
                "NFT belongs to another user — seize or transfer first",
                409,
            )
        from .nft_inventory import cancel_pending_orders_for_slug

        cancel_pending_orders_for_slug(key, reason="admin_grant")
        row.owner = to_user
        row.status = UserNft.STATUS_IN_INVENTORY
        row.reserved_order = None
        row.pre_reserve_status = ""
        row.list_price_stars = 0
        row.listed_at = None
        row.is_frozen = False
        row.withdrawn_at = None
        row.metadata = _stamp_admin(row.metadata, action="grant", admin_username=admin_username, note=note)
        row.save(
            update_fields=[
                "owner",
                "status",
                "reserved_order",
                "pre_reserve_status",
                "list_price_stars",
                "listed_at",
                "is_frozen",
                "withdrawn_at",
                "metadata",
                "updated_at",
            ]
        )
    _record_admin_event(
        to_user,
        slug=key,
        kind=UserNftEvent.KIND_ADMIN_ASSIGN,
        asset=asset,
        payload={"note": note},
    )
    _publish(row)
    return row


@transaction.atomic
def admin_restore_withdrawn_nft(
    row: UserNft,
    *,
    to_user: User,
    admin_username: str = "",
    note: str = "",
) -> UserNft:
    row = UserNft.objects.select_for_update().select_related("asset", "owner").get(pk=row.pk)
    if row.status != UserNft.STATUS_WITHDRAWN:
        raise ClientError("NFT_NOT_WITHDRAWN", "NFT is not marked withdrawn", 409)
    row.owner = to_user
    row.status = UserNft.STATUS_IN_INVENTORY
    row.withdrawn_at = None
    row.is_frozen = False
    row.metadata = _stamp_admin(row.metadata, action="restore_withdrawn", admin_username=admin_username, note=note)
    row.save(update_fields=["owner", "status", "withdrawn_at", "is_frozen", "metadata", "updated_at"])
    _record_admin_event(
        to_user,
        slug=row.asset.slug,
        kind=UserNftEvent.KIND_ADMIN_RESTORE,
        asset=row.asset,
        payload={"note": note, "action": "restore_withdrawn"},
    )
    _publish(row)
    return row


@transaction.atomic
def admin_force_list_nft(
    row: UserNft,
    *,
    price_stars: int,
    admin_username: str = "",
    note: str = "",
) -> UserNft:
    from .nft_inventory import assert_valid_list_price, cancel_pending_orders_for_slug

    row = UserNft.objects.select_for_update().select_related("asset", "owner").get(pk=row.pk)
    if row.owner_id is None:
        raise ClientError("NFT_NO_OWNER", "NFT has no owner to list", 409)
    if row.status in {UserNft.STATUS_WITHDRAWN, UserNft.STATUS_WITHDRAWING, UserNft.STATUS_RESERVED}:
        raise ClientError("NFT_NOT_LISTABLE", "NFT cannot be listed in current state", 409)
    price = assert_valid_list_price(price_stars)
    cancel_pending_orders_for_slug(row.asset.slug, reason="admin_force_list")
    row.status = UserNft.STATUS_LISTED
    row.list_price_stars = price
    row.listed_at = timezone.now()
    row.reserved_order = None
    row.pre_reserve_status = ""
    row.metadata = _stamp_admin(row.metadata, action="force_list", admin_username=admin_username, note=note)
    row.save(
        update_fields=[
            "status",
            "list_price_stars",
            "listed_at",
            "reserved_order",
            "pre_reserve_status",
            "metadata",
            "updated_at",
        ]
    )
    _record_admin_event(
        row.owner,
        slug=row.asset.slug,
        kind=UserNftEvent.KIND_ADMIN_FORCE_LIST,
        asset=row.asset,
        payload={"note": note, "price_stars": price},
    )
    _publish(row)
    return row


@transaction.atomic
def admin_set_nft_frozen(
    row: UserNft,
    *,
    frozen: bool,
    admin_username: str = "",
    note: str = "",
) -> UserNft:
    row = UserNft.objects.select_for_update().select_related("asset", "owner").get(pk=row.pk)
    if frozen and row.status == UserNft.STATUS_LISTED:
        from .nft_inventory import cancel_pending_orders_for_slug

        cancel_pending_orders_for_slug(row.asset.slug, reason="admin_freeze")
        row.status = UserNft.STATUS_IN_INVENTORY
        row.list_price_stars = 0
        row.listed_at = None
    row.is_frozen = frozen
    row.metadata = _stamp_admin(
        row.metadata,
        action="freeze" if frozen else "unfreeze",
        admin_username=admin_username,
        note=note,
    )
    row.save(update_fields=["is_frozen", "status", "list_price_stars", "listed_at", "metadata", "updated_at"])
    _record_admin_event(
        row.owner,
        slug=row.asset.slug,
        kind=UserNftEvent.KIND_ADMIN_FREEZE if frozen else UserNftEvent.KIND_ADMIN_UNFREEZE,
        asset=row.asset,
        payload={"note": note, "frozen": frozen},
    )
    _publish(row)
    return row
