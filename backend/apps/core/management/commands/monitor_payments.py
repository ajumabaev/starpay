from django.core.management.base import BaseCommand

from apps.core.humo_monitor import run_humo_monitor


class Command(BaseCommand):
    help = "Listen to HUMO Telegram bot payment pushes and match exact amounts to orders"

    def add_arguments(self, parser):
        parser.add_argument(
            "--wait",
            action="store_true",
            help="Never exit: wait for Telethon auth and auto-restart on errors (for compose service)",
        )

    def handle(self, *args, **options):
        self.stdout.write("Starting HUMO payment monitor…")
        run_humo_monitor(wait=bool(options.get("wait")))
