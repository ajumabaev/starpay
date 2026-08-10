import os

from celery import Celery
from celery.signals import task_postrun, task_prerun, worker_ready

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("starpay")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


@task_prerun.connect
def _celery_close_old_connections_prerun(*_args, **_kwargs) -> None:
    from django.db import close_old_connections

    close_old_connections()


@task_postrun.connect
def _celery_close_old_connections_postrun(*_args, **_kwargs) -> None:
    from django.db import close_old_connections

    close_old_connections()


@worker_ready.connect
def _enqueue_gift_catalog_sync_on_boot(**_kwargs) -> None:
    """Kick gift + NFT catalog sync as soon as a worker is up."""
    from apps.core.tasks import sync_collectible_nfts_task, sync_telegram_gifts_task

    sync_telegram_gifts_task.delay()
    sync_collectible_nfts_task.delay()
