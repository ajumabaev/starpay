import os

from celery import Celery
from celery.signals import task_postrun, task_prerun, worker_ready

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("starpay")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


def _assert_redis_py_for_celery_broker() -> None:
    """Fail fast when an old image still ships redis-py 5.x (kombu 5.7 Redis transport)."""
    from importlib.metadata import PackageNotFoundError, version

    from packaging.version import Version

    try:
        installed = Version(version("redis"))
    except PackageNotFoundError:
        return
    if installed < Version("6.1.0"):
        raise RuntimeError(
            "redis-py 6.1.0+ is required for Celery's Redis broker (kombu 5.7+); "
            f"installed {installed}. Rebuild the backend image after upgrading requirements.txt."
        )


_assert_redis_py_for_celery_broker()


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
    """Kick gift catalog sync as soon as a worker is up."""
    from apps.core.tasks import sync_telegram_gifts_task

    sync_telegram_gifts_task.delay()
