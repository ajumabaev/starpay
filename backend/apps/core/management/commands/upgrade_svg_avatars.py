"""Re-fetch profile photos stored as Telegram SVG userpics (try Bot API / Telethon)."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.core.models import User
from apps.core.user_profile_photo import sync_user_profile_photo


class Command(BaseCommand):
    help = "Upgrade users/avatars/*.svg to raster when Telegram has a real photo."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        limit = max(1, int(options["limit"] or 100))
        qs = (
            User.objects.exclude(profile_photo="")
            .filter(profile_photo__iendswith=".svg")
            .order_by("id")[:limit]
        )
        upgraded = 0
        skipped = 0
        failed = 0
        for user in qs.iterator():
            rev = (user.telegram_photo_revision or "").strip()
            if not rev:
                skipped += 1
                continue
            result = sync_user_profile_photo(int(user.id), rev, source_url=None)
            if result.get("ok"):
                if result.get("skipped"):
                    skipped += 1
                else:
                    upgraded += 1
            else:
                failed += 1
        self.stdout.write(
            self.style.SUCCESS(f"upgraded={upgraded} skipped={skipped} failed={failed}")
        )