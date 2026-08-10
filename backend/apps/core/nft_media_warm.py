"""Warm Fragment NFT media into Django Redis cache (browse proxy hits)."""

from __future__ import annotations

import logging
from typing import Any

import httpx
from django.core.cache import cache

logger = logging.getLogger(__name__)

# Match api._proxy_fragment_nft_asset cache keys / TTL.
PREVIEW_CACHE_TTL = 86400
WARM_PREVIEW_LIMIT = 96


def warm_fragment_nft_previews(rows: list[dict[str, Any]], *, limit: int = WARM_PREVIEW_LIMIT) -> dict[str, int]:
    """Prefetch medium preview bytes for the first ``limit`` catalog rows."""
    from .telethon_nft import fragment_nft_preview_url

    warmed = 0
    skipped = 0
    failed = 0
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; StarPay/1.0; +https://t.me)",
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }
    try:
        from .outbound_proxy import direct_httpx_client

        with direct_httpx_client(
            timeout=httpx.Timeout(8.0, connect=4.0),
            follow_redirects=True,
            headers=headers,
        ) as client:
            # Direct CDN — do not burn residential proxy traffic on preview bytes.
            for row in (rows or [])[: max(0, int(limit))]:
                slug = str(row.get("slug") or "").strip()
                if not slug:
                    continue
                cache_key = f"nft_frag_preview_v2:{slug}:medium"
                existing = cache.get(cache_key)
                if isinstance(existing, (bytes, bytearray)) and existing:
                    skipped += 1
                    continue
                urls = [
                    fragment_nft_preview_url(slug, size="medium"),
                    fragment_nft_preview_url(slug, size="large"),
                    f"https://nft.fragment.com/gift/{slug}.jpg",
                ]
                content: bytes | None = None
                for url in urls:
                    try:
                        upstream = client.get(url)
                    except Exception:  # noqa: BLE001
                        continue
                    if upstream.status_code != 200 or not upstream.content:
                        continue
                    content = bytes(upstream.content)
                    break
                if not content:
                    failed += 1
                    # Sticky miss so browse proxy does not stampede Fragment.
                    cache.set(f"{cache_key}:miss", "1", timeout=6 * 3600)
                    continue
                cache.set(cache_key, content, timeout=PREVIEW_CACHE_TTL)
                warmed += 1
    except Exception:  # noqa: BLE001
        logger.exception("nft_media_warm_failed")
    logger.info("nft_media_warm warmed=%s skipped=%s failed=%s", warmed, skipped, failed)
    return {"warmed": warmed, "skipped": skipped, "failed": failed}
