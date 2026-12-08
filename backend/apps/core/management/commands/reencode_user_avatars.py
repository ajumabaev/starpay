from django.core.management.base import BaseCommand

from apps.core.user_profile_photo import reencode_stored_user_avatars


class Command(BaseCommand):
    help = "Re-encode stored user profile photos to WebP thumb (128) + preview (256)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=0,
            help="Max users to process (0 = all).",
        )

    def handle(self, *args, **options):
        result = reencode_stored_user_avatars(limit=int(options.get("limit") or 0))
        self.stdout.write(
            self.style.SUCCESS(
                "user avatars "
                f"upgraded={result['upgraded']} skipped={result['skipped']} failed={result['failed']}"
            )
        )