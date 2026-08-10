"""Collectible gift ID discovery + live resale catalog warm."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def sync_collectible_nfts(*, force: bool = False) -> dict:
    """Discover resale base gift IDs (gift ops) and warm the live catalog cache."""
    from .nft_media_warm import warm_fragment_nft_previews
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
    # Cap+rotate — full auto list (~100+) floods GetResaleStarGifts.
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

    # Write-through refresh: do NOT delete Redis first (avoids empty catalog for users).
    rows = fetch_live_resale_catalog(gift_ids, use_cache=False) or []
    media = warm_fragment_nft_previews(rows)
    logger.info(
        "nft_catalog_sync_ok discovered=%s catalog_ids=%s auto=%s items=%s force=%s using_auto=%s media=%s",
        len(discovered),
        len(gift_ids),
        len(auto),
        len(rows),
        force,
        using_auto,
        media,
    )
    return {
        "ok": True,
        "ids_count": len(gift_ids),
        "discovered_count": len(discovered),
        "auto_count": len(auto),
        "items_count": len(rows),
        "using_auto": using_auto,
        "media": media,
    }
