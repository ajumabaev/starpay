"""Upsert fixed system messages into BroadcastMessage."""

from __future__ import annotations

import logging

from django.db import transaction

from .models import BroadcastMessage, BroadcastMessageButton
from .system_broadcast_catalog import system_broadcast_specs

logger = logging.getLogger(__name__)


def sync_system_broadcast_messages() -> dict[str, int]:
    created = 0
    updated = 0
    with transaction.atomic():
        for spec in system_broadcast_specs():
            msg, was_created = BroadcastMessage.objects.update_or_create(
                system_key=spec.system_key,
                defaults={
                    "name": spec.name[:128],
                    "message_kind": BroadcastMessage.KIND_SYSTEM,
                    "system_group": spec.system_group[:32],
                    "schedule_notes": spec.schedule_notes,
                    "webapp_page_key": (spec.webapp_page_key or "home")[:32],
                    "content_type": BroadcastMessage.CONTENT_TEXT,
                    "parse_mode": BroadcastMessage.PARSE_HTML,
                    "text_en": (spec.texts.get("en") or "").strip(),
                    "text_ru": (spec.texts.get("ru") or "").strip(),
                    "text_uz": (spec.texts.get("uz") or "").strip(),
                    "is_active": True,
                },
            )
            if was_created:
                created += 1
            else:
                updated += 1
            if not msg.buttons.exists():
                BroadcastMessageButton.objects.create(
                    message=msg,
                    preset=BroadcastMessageButton.PRESET_OPEN_STARPAY,
                    position=0,
                    is_active=True,
                )
    try:
        # Nested atomic = savepoint so a failed AppConfig read during an older
        # migration (model ahead of schema) cannot abort the outer migration txn.
        with transaction.atomic():
            from .order_system_broadcasts import system_broadcast_timing_help_text
            from .services import order_pending_ttl_minutes

            order_notes = system_broadcast_timing_help_text(
                ttl_minutes=order_pending_ttl_minutes(),
            )
            BroadcastMessage.objects.filter(system_group="order_system").update(
                schedule_notes=order_notes,
            )
    except Exception:  # noqa: BLE001
        logger.exception("sync_system_broadcast_messages_schedule_notes_failed")
    logger.info("sync_system_broadcast_messages created=%s updated=%s", created, updated)
    return {"created": created, "updated": updated}