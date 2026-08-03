from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Start/stop bot container to match Django admin config."

    def handle(self, *args, **options):
        from apps.core.bot_runtime import sync_bot_container

        sync_bot_container()
        self.stdout.write(self.style.SUCCESS("Bot container synced with admin config."))
