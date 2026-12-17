from importlib.metadata import version
from unittest import TestCase

from packaging.version import Version


class CeleryRedisPyVersionTests(TestCase):
    def test_redis_py_meets_kombu_redis_transport_minimum(self) -> None:
        installed = Version(version("redis"))
        self.assertGreaterEqual(
            installed,
            Version("6.1.0"),
            "kombu 5.7 Celery Redis transport requires redis-py 6.1.0+",
        )