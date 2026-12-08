from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.core.models import User
from apps.core.telethon_gifts import clear_app_user_profile_photo_cache
from apps.core.user_profile_photo import (
    _RASTER_SYNC_REVISION,
    probe_profile_photo_sources,
    sync_user_profile_photo,
)


class Command(BaseCommand):
    help = "Fetch/persist Telegram profile photos (Bot → Telethon → Fragment https → R2)."

    def add_arguments(self, parser):
        parser.add_argument("--user-id", type=int, action="append", default=[], help="User pk (repeatable).")
        parser.add_argument("--username", type=str, default="", help="telegram_username (single user).")
        parser.add_argument("--limit", type=int, default=0, help="Max users without ids (0 = none).")
        parser.add_argument(
            "--only-missing",
            action="store_true",
            help="Skip users who already have a non-SVG profile_photo in storage.",
        )
        parser.add_argument(
            "--clear-telethon-cache",
            action="store_true",
            help="Drop app-user Telethon negative/positive cache before sync.",
        )
        parser.add_argument(
            "--verbose",
            action="store_true",
            help="Log probe_profile_photo_sources per user.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Probe only; do not persist.",
        )

    def handle(self, *args, **options):
        user_ids = list(options.get("user_id") or [])
        handle = (options.get("username") or "").strip().lstrip("@")
        limit = int(options.get("limit") or 0)
        only_missing = bool(options.get("only_missing"))
        verbose = bool(options.get("verbose"))
        dry_run = bool(options.get("dry_run"))
        clear_cache = bool(options.get("clear_telethon_cache"))

        qs = User.objects.filter(is_superuser=False).order_by("id")
        if user_ids:
            qs = qs.filter(pk__in=user_ids)
        elif handle:
            qs = qs.filter(telegram_username__iexact=handle)
        elif limit > 0:
            qs = qs[:limit]
        else:
            self.stderr.write(self.style.ERROR("Pass --user-id, --username, or --limit"))
            return

        ok = failed = skipped = 0
        for user in qs.iterator():
            stored = (getattr(user.profile_photo, "name", None) or str(user.profile_photo or "")).lower()
            if only_missing and stored and not stored.endswith(".svg"):
                skipped += 1
                continue
            if clear_cache:
                clear_app_user_profile_photo_cache(
                    telegram_id=int(user.telegram_id or 0),
                    username=user.telegram_username,
                )
            if verbose:
                probe = probe_profile_photo_sources(
                    telegram_id=user.telegram_id,
                    telegram_username=user.telegram_username,
                    source_url=None,
                )
                self.stdout.write(f"user={user.pk} @{user.telegram_username or '-'} probe={probe}")
            if dry_run:
                continue
            result = sync_user_profile_photo(int(user.id), _RASTER_SYNC_REVISION, source_url=None)
            if result.get("ok") and not result.get("skipped"):
                ok += 1
                self.stdout.write(self.style.SUCCESS(f"user={user.pk} synced revision={result.get('revision')}"))
            elif result.get("ok"):
                skipped += 1
                self.stdout.write(f"user={user.pk} skipped={result.get('reason')}")
            else:
                failed += 1
                self.stderr.write(self.style.WARNING(f"user={user.pk} error={result.get('error')}"))

        self.stdout.write(
            self.style.SUCCESS(f"done ok={ok} skipped={skipped} failed={failed} dry_run={dry_run}")
        )