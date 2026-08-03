from django.conf import settings
from django.core.management.base import BaseCommand
from django.test import Client
from urllib.parse import urlparse


class Command(BaseCommand):
    help = "Smoke admin URL mount paths"

    def handle(self, *args, **options):
        host = urlparse(settings.PUBLIC_ORIGIN).hostname or "127.0.0.1"
        client = Client(HTTP_HOST=host)
        for path in (
            "/admin/",
            "/admin/core/user/",
            "/admin/core/buyorder/",
            "/admin/core/asset/",
            "/admin/core/treasuryledgerentry/",
        ):
            response = client.get(path, follow=False)
            # Unauthenticated → redirect to login is fine.
            if response.status_code not in {200, 302}:
                raise RuntimeError(f"Unexpected status {response.status_code} for {path}")
        self.stdout.write(self.style.SUCCESS("smoke_admin ok"))
