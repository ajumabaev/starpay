"""Telethon helpers for NFT custody: list saved unique gifts + transfer out."""

from __future__ import annotations

import logging
from typing import Any

from .exceptions import ClientError
from .models import Account
from .telethon_gifts import _client_for, _ensure_connected, _run

logger = logging.getLogger(__name__)


def _custody_account() -> Account | None:
    from .services import get_nft_custody_account

    return get_nft_custody_account()


def _unique_gift_attrs(gift) -> dict[str, Any]:
    """Extract slug/title/model/backdrop/symbol from a StarGiftUnique."""
    from telethon.tl.types import StarGiftUnique

    if not isinstance(gift, StarGiftUnique):
        return {}
    slug = (getattr(gift, "slug", None) or "").strip()
    title = (getattr(gift, "title", None) or "").strip()
    num = int(getattr(gift, "num", 0) or 0)
    base_id = 0
    gift_id = getattr(gift, "gift_id", None) or getattr(gift, "id", None)
    try:
        base_id = int(gift_id or 0)
    except (TypeError, ValueError):
        base_id = 0

    model = backdrop = symbol = ""
    attrs = list(getattr(gift, "attributes", None) or [])
    for attr in attrs:
        name = type(attr).__name__
        raw = (getattr(attr, "name", None) or getattr(attr, "text", None) or "").strip()
        if "Model" in name and raw:
            model = raw[:128]
        elif "Backdrop" in name and raw:
            backdrop = raw[:128]
        elif "Symbol" in name or "Pattern" in name:
            if raw:
                symbol = raw[:128]
    return {
        "slug": slug,
        "title": title,
        "num": num,
        "base_gift_id": base_id,
        "collection_name": title,
        "model": model,
        "backdrop": backdrop,
        "symbol": symbol,
        "telegram_url": f"https://t.me/nft/{slug}" if slug else "",
    }


def _saved_row_to_dict(saved) -> dict[str, Any] | None:
    gift = getattr(saved, "gift", None)
    meta = _unique_gift_attrs(gift)
    slug = (meta.get("slug") or "").strip()
    if not slug:
        return None
    msg_id = getattr(saved, "msg_id", None)
    try:
        msg_id_i = int(msg_id) if msg_id is not None else None
    except (TypeError, ValueError):
        msg_id_i = None
    from_id = None
    from_id_obj = getattr(saved, "from_id", None)
    if from_id_obj is not None:
        try:
            from_id = int(getattr(from_id_obj, "user_id", None) or from_id_obj)
        except (TypeError, ValueError):
            from_id = None
    transfer_stars = getattr(saved, "transfer_stars", None)
    try:
        transfer_stars_i = int(transfer_stars) if transfer_stars is not None else 0
    except (TypeError, ValueError):
        transfer_stars_i = 0
    return {
        **meta,
        "custody_msg_id": msg_id_i,
        "from_telegram_id": from_id,
        "transfer_stars": transfer_stars_i,
        "date": getattr(saved, "date", None),
    }


async def _list_unique_saved_async(account: Account) -> list[dict[str, Any]]:
    from telethon.tl import functions, types

    client, _ = _client_for(account, purpose="nft_custody")
    async with client:
        await _ensure_connected(client, account)
        me = await client.get_me()
        peer = types.InputPeerSelf()
        if me is not None:
            peer = await client.get_input_entity("me")
        out: list[dict[str, Any]] = []
        offset = ""
        for _ in range(40):
            result = await client(
                functions.payments.GetSavedStarGiftsRequest(
                    peer=peer,
                    offset=offset,
                    limit=100,
                    exclude_unlimited=True,
                    exclude_unique=False,
                )
            )
            gifts = list(getattr(result, "gifts", None) or [])
            if not gifts:
                break
            for saved in gifts:
                row = _saved_row_to_dict(saved)
                if row:
                    out.append(row)
            next_offset = (getattr(result, "next_offset", None) or "").strip()
            if not next_offset or next_offset == offset:
                break
            offset = next_offset
        return out


def list_custody_unique_gifts(account: Account | None = None) -> list[dict[str, Any]]:
    """Return unique collectibles currently held on the custody Telethon account."""
    acc = account or _custody_account()
    if not acc:
        raise ClientError("NFT_CUSTODY_NOT_READY", "NFT custody account is not configured", 503)
    return list(_run(_list_unique_saved_async(acc)) or [])


async def _transfer_unique_async(
    account: Account,
    *,
    msg_id: int,
    to_telegram_id: int,
    transfer_stars: int = 0,
) -> None:
    from telethon.tl import functions, types

    client, _ = _client_for(account, purpose="nft_custody")
    async with client:
        await _ensure_connected(client, account)
        stargift = types.InputSavedStarGiftUser(msg_id=int(msg_id))
        to_peer = await client.get_input_entity(int(to_telegram_id))
        stars = int(transfer_stars or 0)
        if stars > 0:
            invoice = types.InputInvoiceStarGiftTransfer(stargift=stargift, to_id=to_peer)
            form = await client(functions.payments.GetPaymentFormRequest(invoice=invoice))
            await client(
                functions.payments.SendStarsFormRequest(
                    form_id=int(form.form_id),
                    invoice=invoice,
                )
            )
        else:
            await client(
                functions.payments.TransferStarGiftRequest(
                    stargift=stargift,
                    to_id=to_peer,
                )
            )


def transfer_custody_gift_to_user(
    account: Account | None = None,
    *,
    msg_id: int,
    to_telegram_id: int,
    transfer_stars: int = 0,
) -> None:
    """Transfer a saved unique gift from custody account to a Telegram user."""
    acc = account or _custody_account()
    if not acc:
        raise ClientError("NFT_CUSTODY_NOT_READY", "NFT custody account is not configured", 503)
    tid = int(to_telegram_id or 0)
    mid = int(msg_id or 0)
    if tid <= 0 or mid <= 0:
        raise ClientError("NFT_WITHDRAW_INVALID", "Invalid withdraw target or gift", 400)
    try:
        _run(
            _transfer_unique_async(
                acc,
                msg_id=mid,
                to_telegram_id=tid,
                transfer_stars=int(transfer_stars or 0),
            )
        )
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("nft_custody_transfer_failed msg_id=%s to=%s", mid, tid)
        raise ClientError("NFT_WITHDRAW_FAILED", "Could not withdraw NFT", 502) from exc


def enqueue_live_custody_ingest(row: dict[str, Any]) -> None:
    """Enqueue Celery ingest from a Telethon update / scanner hit."""
    slug = str((row or {}).get("slug") or "").strip()
    if not slug:
        return
    from .tasks import ingest_custody_gift_task

    ingest_custody_gift_task.delay(
        slug=slug,
        from_telegram_id=row.get("from_telegram_id"),
        custody_msg_id=row.get("custody_msg_id"),
        raw=row,
    )
