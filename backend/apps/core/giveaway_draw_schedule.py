"""Schedule Celery draw at giveaway ends_at (minute beat remains a backstop)."""

from __future__ import annotations

import logging

from django.core.cache import cache
from django.utils import timezone

from .models import Giveaway

logger = logging.getLogger(__name__)

_CACHE_KEY = "core:giveaway_draw_eta:{giveaway_id}"
_CACHE_TTL_SECONDS = 60 * 60 * 24 * 30


def schedule_giveaway_draw_eta(giveaway: Giveaway) -> None:
    if giveaway.status != Giveaway.STATUS_ACTIVE:
        return
    if giveaway.drawn_at is not None:
        return

    stamp = giveaway.ends_at.isoformat()
    cache_key = _CACHE_KEY.format(giveaway_id=giveaway.pk)
    if cache.get(cache_key) == stamp:
        return
    cache.set(cache_key, stamp, timeout=_CACHE_TTL_SECONDS)

    from .tasks import draw_giveaway_task

    giveaway_id = str(giveaway.pk)
    now = timezone.now()
    if giveaway.ends_at <= now:
        from .giveaways import run_giveaway_draw_if_due

        if run_giveaway_draw_if_due(giveaway_id):
            logger.info("giveaway_draw_sync_immediate id=%s", giveaway_id)
        return

    draw_giveaway_task.apply_async(args=[giveaway_id], eta=giveaway.ends_at)
    logger.info("giveaway_draw_scheduled id=%s eta=%s", giveaway_id, stamp)