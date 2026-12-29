"""Sync bot Docker container with admin config on backend startup."""

from __future__ import annotations

import logging
import os
import sys

logger = logging.getLogger(__name__)


def sync_bot_container() -> None:
    if "runserver" in sys.argv and os.environ.get("RUN_MAIN") != "true":
        return

    try:
        from .bot_docker import (
            bot_env_stale,
            bot_network_stale,
            docker_control_enabled,
            remove_bot,
            restart_bot,
            start_bot,
            status,
        )
        from .services import get_or_create_app_config
    except Exception:
        return

    if not docker_control_enabled():
        return

    try:
        cfg = get_or_create_app_config()
        st = status()
        if cfg.is_runnable():
            if bot_env_stale() or bot_network_stale():
                restart_bot()
                logger.info("bot container recreated (env or compose network changed)")
            elif not st.running:
                start_bot()
                logger.info("bot container started (enabled in admin)")
            return
        # Do not leave an idle/exited bot container when nothing is configured.
        if st.exists:
            remove_bot()
            if (cfg.bot_username or "").strip():
                cfg.bot_username = ""
                cfg.save(update_fields=["bot_username", "updated_at"])
            logger.info("bot container removed (disabled or not configured in admin)")
    except Exception as exc:
        logger.debug("bot container sync skipped: %s", exc)
