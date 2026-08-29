"""Fulfill NFT BuyOrders — inventory custody transfer or Telethon resale."""

from __future__ import annotations

import logging
from typing import Any

from .exceptions import ClientError
from .gift_fulfillment import ensure_gift_account_star_balance
from .models import BuyOrder
from .telethon_gifts import refresh_account_identity
from .telethon_nft import send_collectible_resale_via_telethon

logger = logging.getLogger(__name__)


def _gift_ops_account():
    from .services import get_gift_ops_account

    return get_gift_ops_account()


def _order_nft_fields(order: BuyOrder) -> dict[str, Any]:
    meta = order.metadata or {}
    snap = order.stonfi_raw or {}
    nft = dict(snap.get("nft") or {})
    return {
        "slug": str(nft.get("slug") or meta.get("nft_slug") or "").strip(),
        "stars_price": int(nft.get("stars_price") or meta.get("stars_price") or order.amount_crypto or 0),
        "recipient_telegram_id": int(
            nft.get("recipient_telegram_id") or meta.get("recipient_telegram_id") or 0
        ),
        "inventory": bool(nft.get("inventory") or meta.get("inventory")),
    }


def fulfill_nft_order(order: BuyOrder) -> dict[str, Any]:
    fields = _order_nft_fields(order)
    slug = fields["slug"]
    if fields["inventory"]:
        from .nft_inventory import fulfill_inventory_nft_transfer

        return fulfill_inventory_nft_transfer(order=order)

    star_cost = int(fields["stars_price"])
    recipient_id = int(fields["recipient_telegram_id"])
    if not slug or star_cost <= 0:
        raise ClientError("NFT_SNAPSHOT_INVALID", "Order is missing NFT snapshot", 400)
    if recipient_id <= 0:
        raise ClientError("INVALID_RECIPIENT", "Order is missing recipient telegram id", 400)

    account = _gift_ops_account()
    if not account:
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)

    refresh_account_identity(account)
    topup = ensure_gift_account_star_balance(required=star_cost)
    try:
        send_collectible_resale_via_telethon(
            account,
            recipient_telegram_id=recipient_id,
            slug=slug,
        )
    except ClientError as exc:
        msg = (exc.client_message or "").lower()
        balance_like = "balance" in msg or exc.code == "FRAGMENT_FULFILL_FAILED"
        if balance_like:
            ensure_gift_account_star_balance(required=star_cost)
            send_collectible_resale_via_telethon(
                account,
                recipient_telegram_id=recipient_id,
                slug=slug,
            )
        else:
            raise
    return {"ok": True, "slug": slug, "topup": topup}
