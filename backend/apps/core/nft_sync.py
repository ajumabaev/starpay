"""Collectible gift ID discovery + live resale catalog warm → PostgreSQL."""

from __future__ import annotations

import logging

from .exceptions import ClientError

logger = logging.getLogger(__name__)


def sync_collectible_nfts(*, force: bool = False) -> dict:
    """Discover resale base gift IDs, fetch Telethon pages, persist to DB.

    Authorized ``nft_parse`` accounts scale throughput: each gets a collection
    shard (~48 ids / ~400 listings). Results merge before a single persist.
    """
    from .nft_media_warm import warm_fragment_nft_previews
    from .nft_persist import persist_collectible_catalog
    from .services import get_nft_parse_accounts, get_or_create_app_config
    from .telethon_nft import (
        discover_resale_base_gift_ids,
        fetch_resale_catalog_sharded,
        get_cached_auto_gift_ids,
        refresh_catalog_gift_id_selection,
    )

    from .nft_catalog import is_nft_catalog_enabled

    cfg = get_or_create_app_config()
    if not is_nft_catalog_enabled(cfg):
        logger.info("nft_catalog_sync_skipped reason=nft_catalog_archived_or_disabled")
        return {"ok": True, "skipped": True, "reason": "nft_catalog_archived_or_disabled"}

    try:
        discovered = discover_resale_base_gift_ids(force=force)
    except ClientError as exc:
        if exc.code == "GIFT_ACCOUNT_NOT_READY":
            logger.info("nft_catalog_sync_skipped reason=%s", exc.code)
            return {"ok": True, "skipped": True, "reason": exc.code}
        raise
    parse_accounts = get_nft_parse_accounts()
    worker_count = max(1, len(parse_accounts))
    gift_ids = refresh_catalog_gift_id_selection(
        cfg,
        force=force,
        worker_count=worker_count,
    )
    auto = get_cached_auto_gift_ids()
    using_auto = bool(auto)
    if not gift_ids:
        logger.info("nft_catalog_sync_empty discovered=%s", len(discovered))
        return {
            "ok": True,
            "ids_count": 0,
            "discovered_count": len(discovered),
            "items_count": 0,
            "using_auto": False,
            "workers": worker_count,
        }

    # Still warm Redis for media/detail peek helpers; DB is the browse source of truth.
    rows = fetch_resale_catalog_sharded(gift_ids, accounts=parse_accounts) or []
    persisted = persist_collectible_catalog(rows)
    media = warm_fragment_nft_previews(rows)
    logger.info(
        "nft_catalog_sync_ok discovered=%s catalog_ids=%s auto=%s items=%s force=%s "
        "using_auto=%s workers=%s media=%s persisted=%s",
        len(discovered),
        len(gift_ids),
        len(auto),
        len(rows),
        force,
        using_auto,
        worker_count,
        media,
        persisted,
    )
    return {
        "ok": True,
        "ids_count": len(gift_ids),
        "discovered_count": len(discovered),
        "auto_count": len(auto),
        "items_count": len(rows),
        "using_auto": using_auto,
        "workers": worker_count,
        "persisted": persisted,
        "media": media,
    }
