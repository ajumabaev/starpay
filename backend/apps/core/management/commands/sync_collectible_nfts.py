from django.core.management.base import BaseCommand

from apps.core.nft_sync import sync_collectible_nfts


class Command(BaseCommand):
    help = "Sync Telegram Collectible Gift resale listings into the NFT catalog."

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            help="Reserved for API parity with gift sync (resale always refreshes).",
        )

    def handle(self, *args, **options):
        result = sync_collectible_nfts(force=bool(options.get("force")))
        if result.get("ok"):
            self.stdout.write(self.style.SUCCESS(str(result)))
        else:
            self.stderr.write(self.style.ERROR(str(result)))
