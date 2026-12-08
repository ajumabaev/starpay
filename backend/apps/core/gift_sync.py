"""Gift catalog sync entrypoint (Celery + admin)."""

from __future__ import annotations

import logging

from .exceptions import ClientError
from .gift_media import persist_gift_catalog
from .telethon_gifts import fetch_catalog_rows

logger = logging.getLogger(__name__)


def sync_telegram_gifts(*, force: bool = False) -> dict:
    """Fetch unlimited gifts via Telethon and persist without deleting rows."""
    from django.core.cache import cache

    from .models import TelegramGift
    from .telethon_gifts import STAR_GIFTS_HASH_CACHE_KEY

    # Stale hash + empty DB (failed first sync) would return NotModified forever.
    if force or not TelegramGift.objects.exists():
        cache.delete(STAR_GIFTS_HASH_CACHE_KEY)

    try:
        rows = fetch_catalog_rows()
    except ClientError as exc:
        if exc.code == "GIFT_ACCOUNT_NOT_READY":
            logger.info("gift_catalog_sync_skipped code=%s", exc.code)
            return {"ok": True, "skipped": True, "reason": exc.code}
        logger.warning("gift_catalog_sync_failed code=%s msg=%s", exc.code, exc.client_message)
        return {"ok": False, "reason": exc.code, "error": exc.client_message}
    except Exception as exc:  # noqa: BLE001
        logger.exception("gift_catalog_sync_unexpected")
        return {"ok": False, "reason": "unexpected", "error": str(exc)}
    if rows is None:
        return {"ok": False, "reason": "no_gift_account"}
    # Empty list after NotModified — leave catalog as-is.
    if not rows:
        return {"ok": True, "skipped": True, "reason": "not_modified_or_empty"}
    stats = persist_gift_catalog(rows)
    logger.info("gift_catalog_synced %s", stats)
    _maybe_schedule_gift_media_warm()
    return {"ok": True, **stats}


def _maybe_schedule_gift_media_warm() -> None:
    """After catalog upsert, warm missing sticker files into R2 (deduped, small batches)."""
    from django.core.cache import cache

    lock_key = "core:gift_media_warm_enqueued:v1"
    if not cache.add(lock_key, 1, timeout=900):
        return
    try:
        from .tasks import warm_gift_media_storage_task

        warm_gift_media_storage_task.delay(limit=25, only_missing=True)
    except Exception:  # noqa: BLE001
        cache.delete(lock_key)
        logger.debug("gift_media_warm_enqueue_failed", exc_info=True)
