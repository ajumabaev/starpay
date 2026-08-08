"""Sync unlimited Telegram gifts catalog via Telethon."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.core.gift_sync import sync_telegram_gifts


class Command(BaseCommand):
    help = "Sync unlimited Telegram gifts (Telethon). Never hard-deletes catalog rows."

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            help="Reserved; currently always syncs when an account is ready.",
        )

    def handle(self, *args, **options):
        result = sync_telegram_gifts(force=bool(options.get("force")))
        if not result.get("ok"):
            reason = result.get("reason") or result.get("error") or result
            self.stdout.write(self.style.WARNING(f"Gift sync skipped/failed: {reason}"))
            return
        if result.get("skipped"):
            self.stdout.write(self.style.NOTICE(f"Gift sync skipped: {result}"))
            return
        self.stdout.write(self.style.SUCCESS(f"Gift sync ok: {result}"))
