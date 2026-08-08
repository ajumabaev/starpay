import os

from celery import Celery
from celery.signals import worker_ready

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("starpay")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


@worker_ready.connect
def _enqueue_gift_catalog_sync_on_boot(**_kwargs) -> None:
    """Kick gift catalog sync as soon as a worker is up (hourly beat continues after)."""
    from apps.core.tasks import sync_telegram_gifts_task

    sync_telegram_gifts_task.delay()
