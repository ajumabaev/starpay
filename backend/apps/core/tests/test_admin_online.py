"""Admin dashboard online / visitors table ordering."""

from __future__ import annotations

from datetime import datetime, timezone as dt_timezone

from django.test import SimpleTestCase

from apps.core.admin_online import _latest_activity, _sort_items_by_last_seen


class AdminOnlineSortTests(SimpleTestCase):
    def test_sort_items_newest_first(self):
        older = datetime(2026, 12, 8, 10, 0, 0, tzinfo=dt_timezone.utc)
        newer = datetime(2026, 12, 9, 12, 0, 0, tzinfo=dt_timezone.utc)
        items = [{"user_id": 1, "last_seen": older}, {"user_id": 2, "last_seen": newer}]
        out = _sort_items_by_last_seen(items)
        self.assertEqual(out[0]["user_id"], 2)
        self.assertEqual(out[1]["user_id"], 1)

    def test_latest_activity_picks_max_timestamp(self):
        login = datetime(2026, 12, 9, 10, 0, 0, tzinfo=dt_timezone.utc)
        miniapp = datetime(2026, 12, 9, 11, 30, 0, tzinfo=dt_timezone.utc)
        self.assertEqual(_latest_activity(login, miniapp), miniapp)