from django.core.management.base import BaseCommand

from apps.core.gift_media import backfill_hq_previews


class Command(BaseCommand):
    help = "Render 512px WebP previews from stored TGS for animated gifts (fixes blurry thumbs)."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=0, help="Max revisions to process (0 = all).")

    def handle(self, *args, **options):
        result = backfill_hq_previews(limit=int(options.get("limit") or 0))
        self.stdout.write(
            self.style.SUCCESS(
                f"gift hq previews upgraded={result['upgraded']} failed={result['failed']}"
            )
        )
