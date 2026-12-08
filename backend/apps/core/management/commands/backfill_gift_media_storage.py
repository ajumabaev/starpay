"""Download gift preview/thumb/animated via proxy and persist to MediaAsset (R2)."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.core.gift_media_proxy import download_gift_media
from apps.core.models import TelegramGift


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
            "--kinds",
            type=str,
            default="animated,preview,thumb",
            help="Comma-separated: animated, preview, thumb",
        )

    def handle(self, *args, **options):
        limit = max(1, int(options["limit"] or 50))
        kinds = [k.strip().lower() for k in (options["kinds"] or "").split(",") if k.strip()]
        kinds = [k for k in kinds if k in {"animated", "preview", "thumb"}] or [
            "animated",
            "preview",
            "thumb",
        ]

        qs = TelegramGift.objects.filter(telegram_present=True).order_by("gift_id")
        if options["animated_only"]:
            qs = qs.filter(is_animated=True)
        qs = qs[:limit]

        ok = 0
        failed = 0
        for gift in qs.iterator():
            for kind in kinds:
                if kind == "animated" and not gift.is_animated:
                    continue
                try:
                    download_gift_media(str(gift.gift_id), kind=kind)
                    ok += 1
                except Exception as exc:  # noqa: BLE001
                    failed += 1
                    self.stderr.write(f"gift={gift.gift_id} kind={kind}: {exc}")

        self.stdout.write(self.style.SUCCESS(f"ok={ok} failed={failed} gifts_scanned={qs.count()}"))