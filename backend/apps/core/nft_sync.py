"""Collectible gift ID discovery + live resale catalog warm → PostgreSQL."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def sync_collectible_nfts(*, force: bool = False) -> dict:
    """Discover resale base gift IDs, fetch Telethon pages, persist to DB."""
    from .nft_media_warm import warm_fragment_nft_previews
    from .nft_persist import persist_collectible_catalog
    from .services import get_or_create_app_config
    from .telethon_nft import (
        discover_resale_base_gift_ids,
        fetch_live_resale_catalog,
        get_cached_auto_gift_ids,
        refresh_catalog_gift_id_selection,
    )

    cfg = get_or_create_app_config()
    if not getattr(cfg, "nft_catalog_enabled", True):
        logger.info("nft_catalog_sync_skipped reason=nft_catalog_disabled")
        return {"ok": True, "skipped": True, "reason": "nft_catalog_disabled"}

    discovered = discover_resale_base_gift_ids(force=force)
    gift_ids = refresh_catalog_gift_id_selection(cfg, force=force)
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
        }

    # Still warm Redis for media/detail peek helpers; DB is the browse source of truth.
    rows = fetch_live_resale_catalog(gift_ids, use_cache=False) or []
    persisted = persist_collectible_catalog(rows)
    media = warm_fragment_nft_previews(rows)
    logger.info(
        "nft_catalog_sync_ok discovered=%s catalog_ids=%s auto=%s items=%s force=%s "
        "using_auto=%s media=%s persisted=%s",
        len(discovered),
        len(gift_ids),
        len(auto),
        len(rows),
        force,
        using_auto,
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
        "persisted": persisted,
        "media": media,
    }
