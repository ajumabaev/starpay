"""Tests for live Collectible Gift (NFT) resale catalog + orders."""

from __future__ import annotations

from datetime import datetime, timezone as dt_timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, SimpleTestCase, override_settings

from apps.core.models import Asset
from apps.core.order_notify import format_order_completed_message
from apps.core.services import PRODUCT_NFT, build_quote, create_buy_order, serialize_order
from apps.core.telethon_nft import fragment_nft_media, parse_collectible_gift_ids


User = get_user_model()

_LOC_MEM_CACHE = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "nft-auto-tests",
    }
}


class ParseGiftIdsTests(SimpleTestCase):
    def test_parse_ids(self):
        raw = "# comment\n5170233102089326339\n 42 \nbad\n42\nEQCtonAddress\n0:dead\n"
        self.assertEqual(parse_collectible_gift_ids(raw), [5170233102089326339, 42])


class FragmentCdnTests(SimpleTestCase):
    def test_urls(self):
        media = fragment_nft_media("demo-slug")
        self.assertIn("nft.fragment.com/gift/demo-slug.medium.jpg", media["preview_url"])
        self.assertIn("nft.fragment.com/gift/demo-slug.lottie.json", media["animated_url"])


class NftMixSortTests(SimpleTestCase):
    def test_round_robin_keeps_collection_diversity_and_cheap_order(self):
        from apps.core.api import _mix_nft_rows_round_robin

        rows = [
            {"slug": "A-1", "base_gift_id": 1, "collection_name": "Alpha", "stars_price": 10},
            {"slug": "A-2", "base_gift_id": 1, "collection_name": "Alpha", "stars_price": 11},
            {"slug": "A-3", "base_gift_id": 1, "collection_name": "Alpha", "stars_price": 12},
            {"slug": "B-1", "base_gift_id": 2, "collection_name": "Beta", "stars_price": 100},
            {"slug": "B-2", "base_gift_id": 2, "collection_name": "Beta", "stars_price": 101},
            {"slug": "C-1", "base_gift_id": 3, "collection_name": "Gamma", "stars_price": 50},
        ]
        mixed = _mix_nft_rows_round_robin(rows)
        self.assertEqual({r["collection_name"] for r in mixed}, {"Alpha", "Beta", "Gamma"})
        # Within Alpha, still cheap → expensive across the full list.
        alpha = [r for r in mixed if r["base_gift_id"] == 1]
        self.assertEqual([r["slug"] for r in alpha], ["A-1", "A-2", "A-3"])

    def test_mix_prefers_cheaper_items_earlier(self):
        from apps.core.nft_catalog import _mix_nft_rows_seeded

        rows = []
        # 6 cheap across 2 collections, 2 mid, 2 expensive.
        for i in range(3):
            rows.append({"slug": f"cA-{i}", "base_gift_id": 1, "collection_name": "CheapA", "stars_price": 10 + i})
            rows.append({"slug": f"cB-{i}", "base_gift_id": 2, "collection_name": "CheapB", "stars_price": 12 + i})
        rows.append({"slug": "m-1", "base_gift_id": 3, "collection_name": "Mid", "stars_price": 80})
        rows.append({"slug": "m-2", "base_gift_id": 3, "collection_name": "Mid", "stars_price": 90})
        rows.append({"slug": "h-1", "base_gift_id": 4, "collection_name": "High", "stars_price": 500})
        rows.append({"slug": "h-2", "base_gift_id": 4, "collection_name": "High", "stars_price": 600})

        # Average over several seeds — cheap bias should dominate early slots.
        early_prices: list[int] = []
        late_prices: list[int] = []
        for seed in range(20):
            mixed = _mix_nft_rows_seeded(rows, seed=seed)
            early_prices.extend(int(r["stars_price"]) for r in mixed[:4])
            late_prices.extend(int(r["stars_price"]) for r in mixed[-4:])
        self.assertLess(sum(early_prices) / len(early_prices), sum(late_prices) / len(late_prices))
        # Expensive still appears somewhere.
        all_slugs = {r["slug"] for r in _mix_nft_rows_seeded(rows, seed=1)}
        self.assertTrue({"h-1", "h-2"} <= all_slugs)

    def test_seeded_mix_is_stable_per_seed(self):
        from apps.core.api import _mix_nft_rows_seeded

        rows = [
            {"slug": "A-1", "base_gift_id": 1, "collection_name": "Alpha", "stars_price": 10},
            {"slug": "B-1", "base_gift_id": 2, "collection_name": "Beta", "stars_price": 20},
            {"slug": "C-1", "base_gift_id": 3, "collection_name": "Gamma", "stars_price": 30},
            {"slug": "D-1", "base_gift_id": 4, "collection_name": "Delta", "stars_price": 40},
        ]
        a = [r["slug"] for r in _mix_nft_rows_seeded(rows, seed=42)]
        b = [r["slug"] for r in _mix_nft_rows_seeded(rows, seed=42)]
        c = [r["slug"] for r in _mix_nft_rows_seeded(rows, seed=99)]
        self.assertEqual(a, b)
        self.assertEqual(set(a), set(c))
        # Different seeds usually change bucket order (not guaranteed for tiny sets, but 4 buckets is enough).
        self.assertNotEqual(a, c)


@override_settings(CACHES=_LOC_MEM_CACHE)
class NftStableMixSessionTests(SimpleTestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()

    def test_user_mix_sticky_across_calls(self):
        from apps.core.api import _stable_mix_nft_rows_for_user

        rows = [
            {"slug": "A-1", "base_gift_id": 1, "collection_name": "Alpha", "stars_price": 10},
            {"slug": "B-1", "base_gift_id": 2, "collection_name": "Beta", "stars_price": 20},
            {"slug": "C-1", "base_gift_id": 3, "collection_name": "Gamma", "stars_price": 30},
        ]
        first = [r["slug"] for r in _stable_mix_nft_rows_for_user(rows, user_id=7)]
        second = [r["slug"] for r in _stable_mix_nft_rows_for_user(rows, user_id=7)]
        other = [r["slug"] for r in _stable_mix_nft_rows_for_user(rows, user_id=8)]
        self.assertEqual(first, second)
        self.assertEqual(set(first), {"A-1", "B-1", "C-1"})
        self.assertEqual(set(other), {"A-1", "B-1", "C-1"})

    def test_user_mix_appends_new_slugs(self):
        from apps.core.api import _stable_mix_nft_rows_for_user

        base = [
            {"slug": "A-1", "base_gift_id": 1, "collection_name": "Alpha", "stars_price": 10},
            {"slug": "B-1", "base_gift_id": 2, "collection_name": "Beta", "stars_price": 20},
        ]
        first = [r["slug"] for r in _stable_mix_nft_rows_for_user(base, user_id=3)]
        expanded = base + [
            {"slug": "C-1", "base_gift_id": 3, "collection_name": "Gamma", "stars_price": 30},
        ]
        second = [r["slug"] for r in _stable_mix_nft_rows_for_user(expanded, user_id=3)]
        self.assertEqual(second[: len(first)], first)
        self.assertIn("C-1", second)

    def test_contexts_do_not_overwrite_each_other(self):
        from apps.core.nft_catalog import browse_context_key, sticky_listing_order

        rows = [
            {"slug": "A-1", "base_gift_id": 1, "collection_name": "Alpha", "stars_price": 10},
            {"slug": "B-1", "base_gift_id": 2, "collection_name": "Beta", "stars_price": 20},
            {"slug": "C-1", "base_gift_id": 3, "collection_name": "Gamma", "stars_price": 30},
        ]
        default_ctx = browse_context_key(sort="mix")
        filter_ctx = browse_context_key(sort="mix", collections=["Alpha"])
        default = [r["slug"] for r in sticky_listing_order(rows, user_id=9, context=default_ctx)]
        filtered_rows = [r for r in rows if r["collection_name"] == "Alpha"]
        filtered = [
            r["slug"]
            for r in sticky_listing_order(filtered_rows, user_id=9, context=filter_ctx)
        ]
        again = [r["slug"] for r in sticky_listing_order(rows, user_id=9, context=default_ctx)]
        self.assertEqual(default, again)
        self.assertEqual(filtered, ["A-1"])
        self.assertNotEqual(default_ctx, filter_ctx)


@override_settings(CACHES=_LOC_MEM_CACHE)
class NftAutoDiscoverTests(SimpleTestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()

    def test_is_resale_base_gift(self):
        from apps.core.telethon_nft import _is_resale_base_gift

        class FakeGift:
            def __init__(self, resale):
                self.availability_resale = resale

        with patch("telethon.tl.types.StarGift", FakeGift):
            self.assertTrue(_is_resale_base_gift(FakeGift(3)))
            self.assertFalse(_is_resale_base_gift(FakeGift(0)))
            self.assertFalse(_is_resale_base_gift(FakeGift(None)))
            self.assertFalse(_is_resale_base_gift(SimpleNamespace(availability_resale=9)))

    def test_resolve_auto_beats_manual_bootstrap(self):
        from apps.core.telethon_nft import resolve_nft_gift_ids, set_cached_auto_gift_ids

        # Auto wins even when admin bootstrap IDs are present.
        set_cached_auto_gift_ids([10, 20, 30])
        cfg = SimpleNamespace(nft_collections="99\n88\n")
        self.assertEqual(resolve_nft_gift_ids(cfg), [10, 20, 30])

    def test_catalog_ids_cap_and_stickiness(self):
        from apps.core.telethon_nft import (
            CATALOG_ACTIVE_GIFT_IDS_KEY,
            CATALOG_GIFT_ID_CAP,
            resolve_nft_gift_ids_for_catalog,
            set_cached_auto_gift_ids,
        )
        from django.core.cache import cache

        set_cached_auto_gift_ids(list(range(1, 101)))
        cfg = SimpleNamespace(nft_collections="")
        first = resolve_nft_gift_ids_for_catalog(cfg)
        self.assertEqual(len(first), CATALOG_GIFT_ID_CAP)
        self.assertEqual(resolve_nft_gift_ids_for_catalog(cfg), first)
        packed = cache.get(CATALOG_ACTIVE_GIFT_IDS_KEY)
        self.assertIsInstance(packed, dict)
        self.assertEqual(packed.get("ids"), first)
        self.assertEqual(packed.get("cap"), CATALOG_GIFT_ID_CAP)

    def test_catalog_ids_scale_with_workers(self):
        from apps.core.telethon_nft import (
            CATALOG_GIFT_ID_CAP,
            resolve_nft_gift_ids_for_catalog,
            set_cached_auto_gift_ids,
        )

        set_cached_auto_gift_ids(list(range(1, 201)))
        cfg = SimpleNamespace(nft_collections="")
        one = resolve_nft_gift_ids_for_catalog(cfg, worker_count=1)
        two = resolve_nft_gift_ids_for_catalog(cfg, worker_count=2)
        self.assertEqual(len(one), CATALOG_GIFT_ID_CAP)
        self.assertEqual(len(two), CATALOG_GIFT_ID_CAP * 2)

    def test_shard_gift_ids_round_robin(self):
        from apps.core.telethon_nft import shard_gift_ids

        shards = shard_gift_ids([1, 2, 3, 4, 5], 2)
        self.assertEqual(shards[0], [1, 3, 5])
        self.assertEqual(shards[1], [2, 4])

    def test_resolve_uses_manual_when_auto_empty(self):
        from apps.core.telethon_nft import resolve_nft_gift_ids, set_cached_auto_gift_ids

        set_cached_auto_gift_ids([])
        cfg = SimpleNamespace(nft_collections="99\n88\n")
        self.assertEqual(resolve_nft_gift_ids(cfg), [99, 88])

    def test_resolve_uses_auto_when_manual_empty(self):
        from apps.core.telethon_nft import resolve_nft_gift_ids, set_cached_auto_gift_ids

        set_cached_auto_gift_ids([10, 20])
        cfg = SimpleNamespace(nft_collections="")
        self.assertEqual(resolve_nft_gift_ids(cfg), [10, 20])

    @patch("apps.core.telethon_nft._gift_ops_account")
    @patch("apps.core.telethon_nft._run")
    def test_discover_caches_ids(self, run_mock, account_mock):
        from apps.core.telethon_nft import (
            discover_resale_base_gift_ids,
            get_cached_auto_gift_ids,
        )

        account_mock.return_value = SimpleNamespace(id=1)
        run_mock.return_value = [111, 222]
        ids = discover_resale_base_gift_ids(force=True)
        self.assertEqual(ids, [111, 222])
        self.assertEqual(get_cached_auto_gift_ids(), [111, 222])


@override_settings(CACHES=_LOC_MEM_CACHE)
class NftFairFillTests(SimpleTestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()

    @patch("apps.core.telethon_auth.exclusive_session_lock_yielding")
    @patch("apps.core.telethon_nft._client_for")
    @patch("apps.core.telethon_nft._normalize_unique_gift")
    def test_fair_fill_hits_multiple_collections(self, norm_mock, client_for_mock, lock_mock):
        from contextlib import contextmanager

        from apps.core.telethon_nft import RESALE_MAX_ITEMS_TOTAL, _fetch_resale_catalog_async, _run

        @contextmanager
        def _lock(*_a, **_k):
            yield

        lock_mock.side_effect = lambda *a, **k: _lock()

        call_order: list[int] = []

        class FakeResult:
            def __init__(self, gift_id: int):
                self.gifts = [SimpleNamespace(id=gift_id)]
                self.next_offset = ""

        class FakeClient:
            async def connect(self):
                return None

            async def disconnect(self):
                return None

            async def is_user_authorized(self):
                return True

            async def __call__(self, req):
                gid = int(getattr(req, "gift_id", 0) or 0)
                call_order.append(gid)
                return FakeResult(gid)

        client_for_mock.return_value = (FakeClient(), "/tmp/session")
        seq = {"n": 0}

        def _norm(_gift, fallback_gift_id=0):
            seq["n"] += 1
            return {
                "slug": f"{fallback_gift_id}-{seq['n']}",
                "stars_price": 10 + seq["n"],
                "base_gift_id": int(fallback_gift_id),
                "name": f"N{fallback_gift_id}",
            }

        norm_mock.side_effect = _norm

        # Cap small so sequential fill would only take gift 1 if not round-robin.
        with patch("apps.core.telethon_nft.RESALE_MAX_ITEMS_TOTAL", 3):
            with patch("apps.core.telethon_nft.RESALE_MAX_PAGES_PER_GIFT", 2):
                rows = _run(_fetch_resale_catalog_async(SimpleNamespace(id=1), [1, 2, 3]))

        base_ids = {int(r["base_gift_id"]) for r in rows}
        self.assertGreaterEqual(len(base_ids), 2)
        # Round-robin should request gift ids in rotating order on first wave.
        self.assertEqual(call_order[:3], [1, 2, 3])


@override_settings(CACHES=_LOC_MEM_CACHE)
class NftShardedFetchTests(SimpleTestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()

    def test_sharded_fetch_merges_per_account_caps(self):
        import asyncio

        from apps.core.telethon_nft import RESALE_MAX_ITEMS_TOTAL, fetch_resale_catalog_sharded

        calls: list[tuple[int, list[int]]] = []

        def _run_exec(coro):
            return asyncio.run(coro)

        with patch("apps.core.telethon_nft._run", side_effect=_run_exec):
            with patch("apps.core.telethon_nft._fetch_resale_catalog_async") as fetch_async:

                async def _fake(acc, gids):
                    calls.append((int(acc.pk), list(gids)))
                    return [
                        {
                            "slug": f"a{acc.pk}-g{gid}",
                            "stars_price": 10 + int(gid),
                            "base_gift_id": int(gid),
                        }
                        for gid in gids
                    ]

                fetch_async.side_effect = _fake
                rows = fetch_resale_catalog_sharded(
                    [10, 20, 30, 40],
                    accounts=[SimpleNamespace(pk=1), SimpleNamespace(pk=2)],
                )

        self.assertEqual(len(calls), 2)
        by_acc = {pk: gids for pk, gids in calls}
        self.assertEqual(by_acc[1], [10, 30])
        self.assertEqual(by_acc[2], [20, 40])
        self.assertEqual(len(rows), 4)
        self.assertEqual(len({r["slug"] for r in rows}), 4)
        self.assertEqual(RESALE_MAX_ITEMS_TOTAL, 400)

    def test_failed_shard_redistributed_to_healthy(self):
        import asyncio

        from apps.core.telethon_nft import fetch_resale_catalog_sharded

        calls: list[tuple[int, tuple[int, ...]]] = []

        def _run_exec(coro):
            return asyncio.run(coro)

        with patch("apps.core.telethon_nft._run", side_effect=_run_exec):
            with patch("apps.core.telethon_nft._fetch_resale_catalog_async") as fetch_async:
                with patch("apps.core.services.mark_nft_parse_account_busy"):

                    async def _fake(acc, gids):
                        pk = int(acc.pk)
                        calls.append((pk, tuple(gids)))
                        if pk == 2 and set(gids) == {20, 40}:
                            raise ConnectionError("Proxy connection timed out: 10")
                        return [
                            {
                                "slug": f"a{pk}-g{gid}",
                                "stars_price": 10 + int(gid),
                                "base_gift_id": int(gid),
                            }
                            for gid in gids
                        ]

                    fetch_async.side_effect = _fake
                    rows = fetch_resale_catalog_sharded(
                        [10, 20, 30, 40],
                        accounts=[SimpleNamespace(pk=1), SimpleNamespace(pk=2)],
                    )

        # First wave: both accounts; second wave: leftovers {20,40} on healthy pk=1.
        self.assertGreaterEqual(len(calls), 3)
        first_by_acc = {}
        for pk, gids in calls[:2]:
            first_by_acc[pk] = set(gids)
        self.assertEqual(first_by_acc[1], {10, 30})
        self.assertEqual(first_by_acc[2], {20, 40})
        retry_calls = [(pk, set(gids)) for pk, gids in calls[2:]]
        self.assertTrue(any(pk == 1 and gids == {20, 40} for pk, gids in retry_calls))
        self.assertEqual({r["slug"] for r in rows}, {"a1-g10", "a1-g30", "a1-g20", "a1-g40"})

    def test_transient_shard_error_no_exception_log(self):
        import asyncio
        import logging

        from apps.core.telethon_nft import fetch_resale_catalog_sharded

        def _run_exec(coro):
            return asyncio.run(coro)

        with patch("apps.core.telethon_nft._run", side_effect=_run_exec):
            with patch("apps.core.telethon_nft._fetch_resale_catalog_async") as fetch_async:
                with patch("time.sleep"):
                    with patch("apps.core.services.mark_nft_parse_account_busy"):

                        async def _always_fail(acc, gids):
                            raise ConnectionError("Connection to Telegram failed 5 time(s)")

                        fetch_async.side_effect = _always_fail
                        with self.assertLogs("apps.core.telethon_nft", level="WARNING") as cm:
                            with self.assertRaises(Exception) as raised:
                                fetch_resale_catalog_sharded(
                                    [1, 2],
                                    accounts=[SimpleNamespace(pk=1), SimpleNamespace(pk=2)],
                                )
        from apps.core.exceptions import ClientError

        self.assertIsInstance(raised.exception, ClientError)
        self.assertEqual(raised.exception.code, "NFT_SYNC_FAILED")
        joined = "\n".join(cm.output)
        self.assertIn("nft_catalog_shard_transient", joined)
        self.assertNotIn("nft_catalog_shard_crashed", joined)
        self.assertFalse(
            any(r.levelno >= logging.ERROR and "shard_crashed" in r.getMessage() for r in cm.records)
        )
    def setUp(self):
        from django.core.cache import cache

        cache.clear()

    @patch("apps.core.telethon_nft._gift_ops_account")
    @patch("apps.core.telethon_nft._run")
    def test_catalog_hits_cache_second_call(self, run_mock, account_mock):
        from apps.core.telethon_nft import fetch_live_resale_catalog

        account_mock.return_value = SimpleNamespace(id=1)
        sample = [
            {
                "slug": "cached-1",
                "stars_price": 10,
                "title": "T",
                "name": "T #1",
                "preview_url": "https://nft.fragment.com/gift/cached-1.medium.jpg",
            }
        ]
        run_mock.return_value = sample

        first = fetch_live_resale_catalog([42])
        second = fetch_live_resale_catalog([42])
        self.assertEqual(first[0]["slug"], "cached-1")
        self.assertEqual(second[0]["slug"], "cached-1")
        self.assertEqual(run_mock.call_count, 1)

    @patch("apps.core.telethon_nft._gift_ops_account")
    @patch("apps.core.telethon_nft._run")
    def test_catalog_allow_refresh_false_skips_telethon(self, run_mock, account_mock):
        from django.core.cache import cache
        from apps.core.telethon_nft import _gift_ids_cache_key, fetch_live_resale_catalog

        account_mock.return_value = SimpleNamespace(id=1)
        run_mock.return_value = [{"slug": "warm-1", "stars_price": 3, "title": "W", "name": "W"}]
        fetch_live_resale_catalog([55], use_cache=False)
        self.assertEqual(run_mock.call_count, 1)

        # Expire soft-fresh — browse path must still serve stale without Telethon.
        cache.delete(f"{_gift_ids_cache_key([55])}:fresh")
        rows = fetch_live_resale_catalog([55], allow_refresh=False)
        self.assertEqual(rows[0]["slug"], "warm-1")
        self.assertEqual(run_mock.call_count, 1)
        self.assertEqual(fetch_live_resale_catalog([999], allow_refresh=False), [])

    @patch("apps.core.telethon_nft._gift_ops_account")
    @patch("apps.core.telethon_nft._run")
    def test_catalog_serves_stale_on_error(self, run_mock, account_mock):
        from apps.core.exceptions import ClientError
        from apps.core.telethon_nft import fetch_live_resale_catalog

        account_mock.return_value = SimpleNamespace(id=1)
        run_mock.return_value = [{"slug": "stale-1", "stars_price": 5, "title": "S", "name": "S"}]
        fetch_live_resale_catalog([7])

        from django.core.cache import cache
        from apps.core.telethon_nft import _gift_ids_cache_key

        # Expire soft-fresh marker so the next call attempts refresh.
        cache.delete(f"{_gift_ids_cache_key([7])}:fresh")
        run_mock.side_effect = ClientError("NFT_SYNC_FAILED", "boom", 502)

        rows = fetch_live_resale_catalog([7])
        self.assertEqual(rows[0]["slug"], "stale-1")

    @patch("apps.core.telethon_nft._gift_ops_account")
    @patch("apps.core.telethon_nft._run")
    def test_slug_cache_avoids_unique_fetch(self, run_mock, account_mock):
        from apps.core.telethon_nft import fetch_live_nft_by_slug, fetch_live_resale_catalog

        account_mock.return_value = SimpleNamespace(id=1)
        row = {
            "slug": "slug-hit",
            "stars_price": 12,
            "title": "Hit",
            "name": "Hit #1",
            "preview_url": "https://nft.fragment.com/gift/slug-hit.medium.jpg",
        }
        run_mock.return_value = [row]
        fetch_live_resale_catalog([99])
        # Per-slug cache written by catalog index — no Telethon.
        run_mock.side_effect = AssertionError("should not call Telethon")
        found = fetch_live_nft_by_slug("slug-hit")
        self.assertEqual(found["slug"], "slug-hit")

    @patch("apps.core.telethon_nft.resolve_nft_gift_ids_for_catalog", return_value=[42])
    @patch("apps.core.telethon_nft._gift_ops_account")
    @patch("apps.core.telethon_nft._run")
    @patch("apps.core.telethon_nft.fetch_live_resale_catalog")
    def test_slug_allow_refresh_skips_full_catalog_telethon(
        self, catalog_mock, run_mock, account_mock, _ids
    ):
        """Quote path must never trigger allow_refresh=True full-catalog sync."""
        from apps.core.telethon_nft import fetch_live_nft_by_slug

        account_mock.return_value = SimpleNamespace(id=1)
        catalog_mock.return_value = []
        unique_row = {
            "slug": "live-only",
            "stars_price": 50,
            "title": "Live",
            "name": "Live #1",
        }
        run_mock.return_value = unique_row

        found = fetch_live_nft_by_slug("live-only", allow_refresh=True)
        self.assertEqual(found["slug"], "live-only")
        catalog_mock.assert_called()
        # Catalog lookup is cache-only (no Telethon refresh).
        self.assertFalse(catalog_mock.call_args.kwargs.get("allow_refresh", True))
        run_mock.assert_called_once()


class NftQuoteOrderTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="nft_buyer", password="x")
        Asset.objects.create(
            symbol="NFT",
            name="NFT",
            chain="telegram",
            decimals=0,
            is_enabled=True,
            min_buy_amount=Decimal("1"),
            max_buy_amount=Decimal("1000000"),
            metadata={"product_type": "nft", "provider": "telethon+fragment"},
        )
        self.listing = {
            "slug": "demo-nft-1",
            "num": 1,
            "title": "Demo",
            "collection_name": "Demo",
            "name": "Demo #1",
            "stars_price": 100,
            "model": "A",
            "backdrop": "B",
            "symbol": "C",
            "telegram_url": "https://t.me/nft/demo-nft-1",
            "preview_url": "https://nft.fragment.com/gift/demo-nft-1.medium.jpg",
            "thumb_url": "https://nft.fragment.com/gift/demo-nft-1.medium.jpg",
            "animated_url": "https://nft.fragment.com/gift/demo-nft-1.lottie.json",
            "is_animated": True,
        }

    @patch("apps.core.services.stars_usdt_cost_linear", return_value=Decimal("1.50"))
    @patch("apps.core.telethon_nft.fetch_live_nft_by_slug")
    def test_quote_snapshot(self, fetch_slug, _cost):
        fetch_slug.return_value = dict(self.listing)
        quote = build_quote(asset_symbol="NFT", fiat_currency="UZS", nft_slug="demo-nft-1")
        self.assertEqual(quote["product_type"], PRODUCT_NFT)
        self.assertEqual(quote["quantity"], 100)
        self.assertEqual(quote["nft"]["slug"], "demo-nft-1")
        self.assertIn("nft.fragment.com", quote["nft"]["preview_url"])

    @patch("apps.core.services.stars_usdt_cost_linear", return_value=Decimal("1.50"))
    @patch("apps.core.services.nft_purchase_available", return_value=True)
    @patch("apps.core.telethon_gifts.resolve_gift_recipient")
    @patch("apps.core.telethon_nft.fetch_live_nft_by_slug")
    @patch("apps.core.services._create_pending_payment")
    def test_create_order_snapshot(self, _pay, fetch_slug, resolve, _avail, _cost):
        fetch_slug.return_value = dict(self.listing)
        resolve.return_value = {"username": "buyer", "telegram_id": 12345, "name": "Buyer"}
        order = create_buy_order(
            user=self.user,
            asset_symbol="NFT",
            fiat_currency="UZS",
            recipient="buyer",
            idempotency_key="nft-key-1",
            nft_slug="demo-nft-1",
        )
        self.assertEqual(order.metadata.get("product_type"), "nft")
        self.assertEqual(order.metadata.get("nft_slug"), "demo-nft-1")
        serialized = serialize_order(order)
        self.assertEqual(serialized["nft"]["slug"], "demo-nft-1")
        self.assertIn("fragment.com", serialized["nft"]["preview_url"])


class NftNotifyTests(SimpleTestCase):
    @patch("apps.core.order_notify.Payment.objects")
    def test_nft_message(self, payment_qs):
        payment_qs.filter.return_value.order_by.return_value.first.return_value = SimpleNamespace(
            provider="card_tg"
        )
        order = SimpleNamespace(
            id="ord-nft",
            number=900,
            user=SimpleNamespace(
                telegram_first_name="Ali",
                telegram_last_name="Karimov",
                telegram_username="ali",
            ),
            asset=SimpleNamespace(symbol="NFT"),
            asset_id=1,
            amount_crypto=Decimal("250"),
            amount_fiat=Decimal("99000"),
            fiat_currency="UZS",
            completed_at=datetime(2026, 7, 2, 4, 47, 20, tzinfo=dt_timezone.utc),
            metadata={
                "product_type": "nft",
                "nft_slug": "secret-slug",
                "title": "Secret NFT",
            },
            quantity=250,
            stonfi_raw={"nft": {"slug": "secret-slug", "title": "Secret NFT"}},
        )
        text = format_order_completed_message(order)
        self.assertIn("Тип: NFT", text)
        self.assertIn("Количество: 1 подарок", text)
        self.assertNotIn("Secret NFT", text)


class NftFulfillmentTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="nft_ff", password="x")
        Asset.objects.create(
            symbol="NFT",
            name="NFT",
            chain="telegram",
            decimals=0,
            is_enabled=True,
            min_buy_amount=Decimal("1"),
            max_buy_amount=Decimal("1000000"),
            metadata={"product_type": "nft"},
        )

    @patch("apps.core.nft_fulfillment.send_collectible_resale_via_telethon")
    @patch("apps.core.nft_fulfillment.ensure_gift_account_star_balance", return_value={"ok": True})
    @patch("apps.core.nft_fulfillment.refresh_account_identity")
    def test_fulfill_ok(self, _refresh, _topup, send):
        from apps.core.models import BuyOrder
        from apps.core.nft_fulfillment import fulfill_nft_order

        asset = Asset.objects.get(symbol="NFT")
        order = BuyOrder.objects.create(
            user=self.user,
            asset=asset,
            number=1,
            status=BuyOrder.STATUS_FULFILLING,
            amount_crypto=Decimal("50"),
            recipient="buyer",
            destination_address="buyer",
            fiat_currency="UZS",
            amount_fiat=Decimal("10000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.03"),
            margin_percent=3,
            metadata={
                "product_type": "nft",
                "nft_slug": "sale-1",
                "stars_price": 50,
                "recipient_telegram_id": 42,
            },
            stonfi_raw={
                "nft": {
                    "slug": "sale-1",
                    "stars_price": 50,
                    "recipient_telegram_id": 42,
                }
            },
            idempotency_key="nft-ff-1",
        )
        with patch("apps.core.nft_fulfillment._gift_ops_account", return_value=MagicMock()):
            result = fulfill_nft_order(order)
        self.assertTrue(result["ok"])
        send.assert_called_once()
