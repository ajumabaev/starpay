"""Download gift preview/thumb/animated via proxy and persist to MediaAsset (R2)."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.core.gift_media import warm_gift_media_storage


class Command(BaseCommand):
    help = "Warm gift media into library storage (R2 when USE_R2_MEDIA is on)."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50, help="Max gifts per run")
        parser.add_argument(
            "--animated-only",
            action="store_true",
            help="Only gifts marked is_animated",
        )
        parser.add_argument(
            "--all",
            action="store_true",
            help="Re-warm gifts that already have media_revision",
        )
        parser.add_argument(
            "--kinds",
            type=str,
            default="animated,preview,thumb",
            help="Comma-separated: animated, preview, thumb",
        )

    def handle(self, *args, **options):
        limit = max(1, int(options["limit"] or 50))
        kinds = tuple(k.strip().lower() for k in (options["kinds"] or "").split(",") if k.strip())
        result = warm_gift_media_storage(
            limit=limit,
            kinds=kinds,
            only_missing=not bool(options["all"]),
            animated_only=bool(options["animated_only"]),
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"ok={result['ok']} failed={result['failed']} gifts_scanned={result['gifts_scanned']}"
            )
        )