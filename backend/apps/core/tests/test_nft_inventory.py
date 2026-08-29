"""Tests for user NFT custody marketplace (inventory + listed buy)."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, TransactionTestCase

from apps.core.models import Asset, BuyOrder, DepositGiftGuideFrame, MediaAsset, NftAsset, RewardBalance, RewardLedgerEntry, UserNft
from apps.core.exceptions import ClientError
from apps.core.nft_inventory import (
    claim_pending_nfts_for_user,
    DEFAULT_NFT_DEPOSIT_GIFT_GUIDE_IMAGES,
    compute_nft_sale_fee_stars,
    compute_nft_sale_seller_net,
    deposit_gift_guide_images,
    facets_from_qs,
    fulfill_inventory_nft_transfer,
    get_marketplace_listed_nft,
    ingest_custody_gift,
    inventory_qs_for_user,
    list_user_nft,
    listed_user_nfts_qs,
    reconcile_nft_custody,
    reserve_listed_nft,
    unlist_user_nft,
    update_list_price,
    user_nft_to_api_dict,
)
from apps.core.rewards import apply_reward_ledger_entry
from apps.core.services import PRODUCT_NFT, create_buy_order, get_or_create_app_config

User = get_user_model()


def _enable_inventory():
    cfg = get_or_create_app_config()
    cfg.nft_inventory_enabled = True
    cfg.nft_custody_use_gift_ops_account = True
    cfg.buy_uzs_enabled = True
    cfg.save()
    return cfg


def _ensure_nft_asset_symbol():
    asset, _ = Asset.objects.get_or_create(
        symbol="NFT",
        defaults={
            "name": "NFT",
            "chain": "telegram",
            "decimals": 0,
            "is_enabled": True,
            "min_buy_amount": Decimal("1"),
            "max_buy_amount": Decimal("1000000"),
            "metadata": {"product_type": PRODUCT_NFT, "provider": "custody"},
        },
    )
    meta = dict(asset.metadata or {})
    meta["product_type"] = PRODUCT_NFT
    asset.metadata = meta
    asset.is_enabled = True
    asset.save()
    return asset


def _credit_stars(user, amount: int) -> None:
    apply_reward_ledger_entry(
        user=user,
        entry_type=RewardLedgerEntry.CREDIT,
        amount=Decimal(amount),
        reason=RewardLedgerEntry.REASON_ADMIN_ADJUST,
        idempotency_key=f"test_credit:{user.id}:{amount}:{RewardLedgerEntry.objects.count()}",
    )


class NftInventoryOwnershipTests(TestCase):
    def setUp(self):
        _enable_inventory()
        _ensure_nft_asset_symbol()
        self.user_a = User.objects.create_user(username="alice_nft", password="x", telegram_id=101)
        self.user_a.telegram_username = "alice"
        self.user_a.save()
        self.user_b = User.objects.create_user(username="bob_nft", password="x", telegram_id=102)
        self.user_b.telegram_username = "bob"
        self.user_b.save()

    def test_unique_slug_one_live_ownership(self):
        ingest_custody_gift(slug="gift-1", from_telegram_id=101, custody_msg_id=11)
        self.assertEqual(UserNft.objects.filter(asset__slug="gift-1").count(), 1)
        ingest_custody_gift(slug="gift-1", from_telegram_id=102, custody_msg_id=11)
        rows = list(UserNft.objects.filter(asset__slug="gift-1"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].owner_id, self.user_a.id)
        self.assertEqual(rows[0].deposited_from_telegram_id, 101)

    def test_reconcile_does_not_reassign_after_sale(self):
        ingest_custody_gift(slug="sold-1", from_telegram_id=101, custody_msg_id=22)
        row = UserNft.objects.get(asset__slug="sold-1")
        row.owner = self.user_b
        row.status = UserNft.STATUS_IN_INVENTORY
        row.save()
        live = [
            {
                "slug": "sold-1",
                "from_telegram_id": 101,
                "custody_msg_id": 22,
                "title": "Sold",
                "num": 1,
            }
        ]
        with patch("apps.core.telethon_custody.list_custody_unique_gifts", return_value=live):
            result = reconcile_nft_custody()
        self.assertTrue(result.get("ok"))
        row.refresh_from_db()
        self.assertEqual(row.owner_id, self.user_b.id)

    def test_reconcile_does_not_mark_reserved_missing(self):
        ingest_custody_gift(slug="rsv-1", from_telegram_id=101, custody_msg_id=23)
        list_user_nft(self.user_a, "rsv-1", price_stars=100)
        nft_asset = Asset.objects.get(symbol="NFT")
        order = BuyOrder.objects.create(
            user=self.user_b,
            asset=nft_asset,
            number=910001,
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            amount_crypto=Decimal("100"),
            recipient="bob",
            destination_address="bob",
            fiat_currency="UZS",
            amount_fiat=Decimal("0"),
            amount_usdt_cost=Decimal("0"),
            amount_usdt_charged=Decimal("0"),
            margin_percent=0,
            idempotency_key="rsv-order",
            metadata={"product_type": "nft", "nft_slug": "rsv-1", "inventory": True},
            stonfi_raw={"nft": {"slug": "rsv-1", "inventory": True}},
        )
        reserve_listed_nft(slug="rsv-1", order=order, expected_price_stars=100)
        with patch("apps.core.telethon_custody.list_custody_unique_gifts", return_value=[]):
            result = reconcile_nft_custody()
        self.assertTrue(result.get("ok"))
        row = UserNft.objects.get(asset__slug="rsv-1")
        self.assertEqual(row.status, UserNft.STATUS_RESERVED)
        self.assertEqual(result.get("missing"), 0)

    def test_reconcile_does_not_mark_withdrawing_missing(self):
        ingest_custody_gift(slug="wd-race", from_telegram_id=101, custody_msg_id=24)
        row = UserNft.objects.get(asset__slug="wd-race")
        row.status = UserNft.STATUS_WITHDRAWING
        row.metadata = {"withdraw_attempt": 1, "withdraw_telegram_id": 555}
        row.save(update_fields=["status", "metadata"])
        with patch("apps.core.telethon_custody.list_custody_unique_gifts", return_value=[]):
            result = reconcile_nft_custody()
        self.assertTrue(result.get("ok"))
        row.refresh_from_db()
        self.assertEqual(row.status, UserNft.STATUS_WITHDRAWING)
        self.assertEqual(result.get("missing"), 0)

    def test_redeposit_after_withdrawn_assigns_new_depositor(self):
        ingest_custody_gift(slug="redep-1", from_telegram_id=101, custody_msg_id=25)
        row = UserNft.objects.get(asset__slug="redep-1")
        row.status = UserNft.STATUS_WITHDRAWN
        row.withdrawn_at = row.deposited_at
        row.save(update_fields=["status", "withdrawn_at"])
        ingest_custody_gift(slug="redep-1", from_telegram_id=102, custody_msg_id=25)
        row.refresh_from_db()
        self.assertEqual(row.owner_id, self.user_b.id)
        self.assertEqual(row.status, UserNft.STATUS_IN_INVENTORY)
        self.assertEqual(row.deposited_from_telegram_id, 102)
        # Stale sender cannot reclaim.
        ingest_custody_gift(slug="redep-1", from_telegram_id=101, custody_msg_id=25)
        row.refresh_from_db()
        self.assertEqual(row.owner_id, self.user_b.id)

    def test_pending_claim_attaches_on_claim(self):
        ingest_custody_gift(slug="park-1", from_telegram_id=999001, custody_msg_id=33)
        row = UserNft.objects.get(asset__slug="park-1")
        self.assertEqual(row.status, UserNft.STATUS_PENDING_CLAIM)
        self.assertIsNone(row.owner_id)
        newbie = User.objects.create_user(
            username="newbie_nft", password="x", telegram_id=999001
        )
        n = claim_pending_nfts_for_user(newbie)
        self.assertEqual(n, 1)
        row.refresh_from_db()
        self.assertEqual(row.owner_id, newbie.id)
        self.assertEqual(row.status, UserNft.STATUS_IN_INVENTORY)

    @patch("apps.core.services.get_nft_custody_account", return_value=object())
    @patch("apps.core.services.nft_purchase_available", return_value=True)
    def test_stars_buy_completes_and_moves_balances(self, _avail, _custody):
        ingest_custody_gift(slug="xfer-1", from_telegram_id=101, custody_msg_id=55)
        list_user_nft(self.user_a, "xfer-1", price_stars=7500)
        _credit_stars(self.user_b, 10_000)
        order = create_buy_order(
            user=self.user_b,
            asset_symbol="NFT",
            fiat_currency="UZS",
            recipient="",
            idempotency_key="nft-buy-xfer",
            nft_slug="xfer-1",
            validate_recipient_live=False,
        )
        self.assertEqual(order.status, BuyOrder.STATUS_COMPLETED)
        self.assertFalse(order.payments.exists())
        row = UserNft.objects.get(asset__slug="xfer-1")
        self.assertEqual(row.owner_id, self.user_b.id)
        self.assertEqual(row.status, UserNft.STATUS_IN_INVENTORY)
        self.assertEqual(row.list_price_stars, 0)
        seller_bal = RewardBalance.objects.get(user=self.user_a, asset_symbol="STARS")
        buyer_bal = RewardBalance.objects.get(user=self.user_b, asset_symbol="STARS")
        self.assertEqual(seller_bal.available, Decimal("7425"))
        self.assertEqual(buyer_bal.available, Decimal("2500"))
        sale = RewardLedgerEntry.objects.get(idempotency_key=f"nft_sale:{order.id}")
        self.assertEqual(sale.reason, RewardLedgerEntry.REASON_NFT_SALE)
        self.assertEqual(sale.amount, Decimal("7425"))
        self.assertEqual(sale.metadata.get("fee_stars"), 75)
        self.assertEqual(sale.metadata.get("gross_stars"), 7500)
        debit = RewardLedgerEntry.objects.get(idempotency_key=f"order_nft:{order.id}")
        self.assertEqual(debit.reason, RewardLedgerEntry.REASON_ORDER_NFT)
        self.assertEqual(debit.entry_type, RewardLedgerEntry.DEBIT)

    @patch("apps.core.services.get_nft_custody_account", return_value=object())
    @patch("apps.core.services.nft_purchase_available", return_value=True)
    def test_stars_buy_rejects_insufficient_balance(self, _avail, _custody):
        ingest_custody_gift(slug="poor-1", from_telegram_id=101, custody_msg_id=56)
        list_user_nft(self.user_a, "poor-1", price_stars=5000)
        _credit_stars(self.user_b, 100)
        with self.assertRaises(ClientError) as ctx:
            create_buy_order(
                user=self.user_b,
                asset_symbol="NFT",
                fiat_currency="UZS",
                recipient="",
                idempotency_key="nft-buy-poor",
                nft_slug="poor-1",
                validate_recipient_live=False,
            )
        self.assertEqual(ctx.exception.code, "INSUFFICIENT_REWARD_BALANCE")
        row = UserNft.objects.get(asset__slug="poor-1")
        self.assertEqual(row.status, UserNft.STATUS_LISTED)
        self.assertEqual(row.owner_id, self.user_a.id)
        self.assertFalse(BuyOrder.objects.filter(idempotency_key="nft-buy-poor").exists())

    def test_reserve_rejects_price_mismatch(self):
        ingest_custody_gift(slug="price-race", from_telegram_id=101, custody_msg_id=57)
        list_user_nft(self.user_a, "price-race", price_stars=1000)
        nft_asset = Asset.objects.get(symbol="NFT")
        order = BuyOrder.objects.create(
            user=self.user_b,
            asset=nft_asset,
            number=910003,
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            amount_crypto=Decimal("1000"),
            recipient="bob",
            destination_address="bob",
            fiat_currency="UZS",
            amount_fiat=Decimal("0"),
            amount_usdt_cost=Decimal("0"),
            amount_usdt_charged=Decimal("0"),
            margin_percent=0,
            idempotency_key="price-race-o",
            metadata={"product_type": "nft", "nft_slug": "price-race", "inventory": True},
        )
        update_list_price(self.user_a, "price-race", price_stars=2000)
        with self.assertRaises(ClientError) as ctx:
            reserve_listed_nft(slug="price-race", order=order, expected_price_stars=1000)
        self.assertEqual(ctx.exception.code, "NFT_PRICE_CHANGED")
        row = UserNft.objects.get(asset__slug="price-race")
        self.assertEqual(row.status, UserNft.STATUS_LISTED)
        self.assertEqual(row.list_price_stars, 2000)

    def test_fulfill_idempotent_after_partial_success(self):
        ingest_custody_gift(slug="idem-1", from_telegram_id=101, custody_msg_id=58)
        list_user_nft(self.user_a, "idem-1", price_stars=300)
        nft_asset = Asset.objects.get(symbol="NFT")
        order = BuyOrder.objects.create(
            user=self.user_b,
            asset=nft_asset,
            number=910002,
            status=BuyOrder.STATUS_PAID,
            amount_crypto=Decimal("300"),
            recipient="bob",
            destination_address="bob",
            fiat_currency="UZS",
            amount_fiat=Decimal("0"),
            amount_usdt_cost=Decimal("0"),
            amount_usdt_charged=Decimal("0"),
            margin_percent=0,
            idempotency_key="idem-order",
            metadata={
                "product_type": "nft",
                "nft_slug": "idem-1",
                "inventory": True,
                "list_price_stars": 300,
            },
            stonfi_raw={"nft": {"slug": "idem-1", "inventory": True, "list_price_stars": 300}},
        )
        reserve_listed_nft(slug="idem-1", order=order, expected_price_stars=300)
        first = fulfill_inventory_nft_transfer(order=order)
        second = fulfill_inventory_nft_transfer(order=order)
        self.assertTrue(first.get("ok"))
        self.assertTrue(second.get("ok"))
        self.assertTrue(second.get("idempotent"))
        self.assertEqual(
            RewardLedgerEntry.objects.filter(idempotency_key=f"nft_sale:{order.id}").count(),
            1,
        )
        row = UserNft.objects.get(asset__slug="idem-1")
        self.assertEqual(row.owner_id, self.user_b.id)

    def test_marketplace_hides_owner_id_from_strangers(self):
        ingest_custody_gift(slug="hide-1", from_telegram_id=101, custody_msg_id=59)
        list_user_nft(self.user_a, "hide-1", price_stars=50)
        row = UserNft.objects.get(asset__slug="hide-1")
        as_owner = user_nft_to_api_dict(row, viewer=self.user_a)
        as_stranger = user_nft_to_api_dict(row, viewer=self.user_b)
        self.assertEqual(as_owner["owner_id"], self.user_a.id)
        self.assertIsNone(as_stranger["owner_id"])


class NftInventoryConcurrencyTests(TransactionTestCase):
    def setUp(self):
        _enable_inventory()
        _ensure_nft_asset_symbol()
        self.seller = User.objects.create_user(
            username="seller_nft", password="x", telegram_id=201
        )
        self.buyer1 = User.objects.create_user(username="b1_nft", password="x", telegram_id=202)
        self.buyer2 = User.objects.create_user(username="b2_nft", password="x", telegram_id=203)
        ingest_custody_gift(slug="race-1", from_telegram_id=201, custody_msg_id=66)
        list_user_nft(self.seller, "race-1", price_stars=9000)

    def test_concurrent_reserve_only_one_wins(self):
        asset = NftAsset.objects.get(slug="race-1")
        nft_asset = Asset.objects.get(symbol="NFT")
        order1 = BuyOrder.objects.create(
            user=self.buyer1,
            asset=nft_asset,
            number=900001,
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            amount_crypto=Decimal("9000"),
            recipient="b1",
            destination_address="b1",
            fiat_currency="UZS",
            amount_fiat=Decimal("0"),
            amount_usdt_cost=Decimal("0"),
            amount_usdt_charged=Decimal("0"),
            margin_percent=0,
            idempotency_key="race-o1",
            metadata={"product_type": "nft", "nft_slug": "race-1", "inventory": True},
            stonfi_raw={"nft": {"slug": "race-1", "inventory": True}},
        )
        order2 = BuyOrder.objects.create(
            user=self.buyer2,
            asset=nft_asset,
            number=900002,
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            amount_crypto=Decimal("9000"),
            recipient="b2",
            destination_address="b2",
            fiat_currency="UZS",
            amount_fiat=Decimal("0"),
            amount_usdt_cost=Decimal("0"),
            amount_usdt_charged=Decimal("0"),
            margin_percent=0,
            idempotency_key="race-o2",
            metadata={"product_type": "nft", "nft_slug": "race-1", "inventory": True},
            stonfi_raw={"nft": {"slug": "race-1", "inventory": True}},
        )
        reserve_listed_nft(slug="race-1", order=order1, expected_price_stars=9000)
        with self.assertRaises(ClientError):
            reserve_listed_nft(slug="race-1", order=order2, expected_price_stars=9000)
        row = UserNft.objects.get(asset=asset)
        self.assertEqual(row.reserved_order_id, order1.id)
        self.assertEqual(row.status, UserNft.STATUS_RESERVED)


class NftDepositGiftGuideImagesTests(TestCase):
    def _frame(self, cfg, *, url: str, sort_order: int) -> None:
        media = MediaAsset.objects.create(
            title=f"Guide {sort_order + 1}",
            external_url=url,
            is_validated=True,
        )
        DepositGiftGuideFrame.objects.create(
            app_config=cfg,
            media=media,
            sort_order=sort_order,
        )

    def test_defaults_when_config_empty(self):
        cfg = get_or_create_app_config()
        DepositGiftGuideFrame.objects.filter(app_config=cfg).delete()
        self.assertEqual(deposit_gift_guide_images(), list(DEFAULT_NFT_DEPOSIT_GIFT_GUIDE_IMAGES))

    def test_custom_urls_keep_order_without_cap(self):
        cfg = get_or_create_app_config()
        DepositGiftGuideFrame.objects.filter(app_config=cfg).delete()
        urls = [
            "https://cdn.example/a.png",
            "https://cdn.example/b.png",
            "https://cdn.example/c.png",
            "https://cdn.example/d.png",
            "https://cdn.example/e.png",
        ]
        for index, url in enumerate(urls):
            self._frame(cfg, url=url, sort_order=index)
        self.assertEqual(deposit_gift_guide_images(), urls)

    def test_partial_config_returns_only_configured_frames(self):
        cfg = get_or_create_app_config()
        DepositGiftGuideFrame.objects.filter(app_config=cfg).delete()
        self._frame(cfg, url="https://cdn.example/only-one.png", sort_order=0)
        self.assertEqual(deposit_gift_guide_images(), ["https://cdn.example/only-one.png"])


class NftMarketplaceDetailVisibilityTests(TestCase):
    def setUp(self):
        _enable_inventory()
        _ensure_nft_asset_symbol()
        self.owner = User.objects.create_user(username="owner_vis", password="x", telegram_id=201)
        self.owner.telegram_username = "owner_vis"
        self.owner.save()
        self.stranger = User.objects.create_user(username="stranger_vis", password="x", telegram_id=202)
        ingest_custody_gift(slug="private-1", from_telegram_id=201, custody_msg_id=77)

    def test_unlisted_nft_is_marketplace_404(self):
        row = UserNft.objects.get(asset__slug="private-1")
        self.assertEqual(row.status, UserNft.STATUS_IN_INVENTORY)
        with self.assertRaises(ClientError) as ctx:
            get_marketplace_listed_nft("private-1")
        self.assertEqual(ctx.exception.code, "NFT_UNAVAILABLE")
        self.assertEqual(ctx.exception.status_code, 404)

    def test_listed_nft_is_visible_on_marketplace(self):
        list_user_nft(self.owner, "private-1", price_stars=1200)
        row = get_marketplace_listed_nft("private-1")
        self.assertEqual(row.asset.slug, "private-1")
        self.assertEqual(row.status, UserNft.STATUS_LISTED)

    def test_unlist_hides_from_marketplace_again(self):
        list_user_nft(self.owner, "private-1", price_stars=1200)
        unlist_user_nft(self.owner, "private-1")
        with self.assertRaises(ClientError) as ctx:
            get_marketplace_listed_nft("private-1")
        self.assertEqual(ctx.exception.status_code, 404)


class NftListPriceBoundsTests(TestCase):
    def setUp(self):
        _enable_inventory()
        _ensure_nft_asset_symbol()
        self.owner = User.objects.create_user(username="owner_price", password="x", telegram_id=301)
        self.owner.telegram_username = "owner_price"
        self.owner.save()
        ingest_custody_gift(slug="price-1", from_telegram_id=301, custody_msg_id=88)

    def test_default_bounds_reject_over_max(self):
        from apps.core.nft_inventory import assert_valid_list_price

        with self.assertRaises(ClientError) as ctx:
            assert_valid_list_price(1_000_001)
        self.assertEqual(ctx.exception.code, "INVALID_PRICE")

    def test_default_bounds_accept_edges(self):
        from apps.core.nft_inventory import assert_valid_list_price

        self.assertEqual(assert_valid_list_price(1), 1)
        self.assertEqual(assert_valid_list_price(1_000_000), 1_000_000)

    def test_config_overrides_bounds(self):
        from apps.core.nft_inventory import assert_valid_list_price

        cfg = get_or_create_app_config()
        cfg.nft_list_min_stars = 100
        cfg.nft_list_max_stars = 500
        cfg.save()
        self.assertEqual(assert_valid_list_price(100, cfg=cfg), 100)
        with self.assertRaises(ClientError):
            assert_valid_list_price(99, cfg=cfg)
        with self.assertRaises(ClientError):
            assert_valid_list_price(501, cfg=cfg)


class NftWithdrawLockScopeTests(TestCase):
    def setUp(self):
        _enable_inventory()
        _ensure_nft_asset_symbol()
        self.owner = User.objects.create_user(username="wd_owner", password="x", telegram_id=401)
        self.owner.telegram_username = "wd_owner"
        self.owner.save()
        apply_reward_ledger_entry(
            user=self.owner,
            entry_type=RewardLedgerEntry.CREDIT,
            amount=Decimal("100"),
            reason=RewardLedgerEntry.REASON_ADMIN_ADJUST,
            idempotency_key="wd_owner:seed",
        )
        ingest_custody_gift(slug="wd-1", from_telegram_id=401, custody_msg_id=99)

    def test_withdraw_debits_configured_fee(self):
        from apps.core.nft_inventory import withdraw_user_nft

        cfg = get_or_create_app_config()
        cfg.nft_withdraw_fee_stars = 25
        cfg.save(update_fields=["nft_withdraw_fee_stars"])

        with (
            patch(
                "apps.core.telethon_gifts.resolve_gift_recipient",
                return_value={"telegram_id": 555, "username": "dest"},
            ),
            patch("apps.core.telethon_custody.transfer_custody_gift_to_user", return_value=None),
        ):
            withdraw_user_nft(self.owner, "wd-1", recipient="dest")

        bal = RewardBalance.objects.get(user=self.owner)
        self.assertEqual(bal.available, Decimal("75"))
        self.assertTrue(
            RewardLedgerEntry.objects.filter(
                user=self.owner,
                reason=RewardLedgerEntry.REASON_NFT_WITHDRAW_FEE,
                amount=Decimal("25"),
            ).exists()
        )

    def test_withdraw_insufficient_fee_balance(self):
        from apps.core.nft_inventory import withdraw_user_nft

        RewardBalance.objects.filter(user=self.owner).update(available=Decimal("10"))

        with patch(
            "apps.core.telethon_gifts.resolve_gift_recipient",
            return_value={"telegram_id": 555, "username": "dest"},
        ):
            with self.assertRaises(ClientError) as ctx:
                withdraw_user_nft(self.owner, "wd-1", recipient="dest")
        self.assertEqual(ctx.exception.code, "INSUFFICIENT_REWARD_BALANCE")
        self.assertEqual(
            UserNft.objects.get(asset__slug="wd-1").status,
            UserNft.STATUS_IN_INVENTORY,
        )

    def test_withdraw_releases_row_lock_before_telethon(self):
        from apps.core.nft_inventory import withdraw_user_nft

        lock_held_during_transfer = {"value": None}

        def fake_transfer(*, msg_id, to_telegram_id):
            # If row lock were still held, this select_for_update would block forever.
            # In the same connection we can still read; assert status is withdrawing.
            row = UserNft.objects.get(asset__slug="wd-1")
            lock_held_during_transfer["value"] = row.status
            return None

        with (
            patch(
                "apps.core.telethon_gifts.resolve_gift_recipient",
                return_value={"telegram_id": 555, "username": "dest"},
            ),
            patch(
                "apps.core.telethon_custody.transfer_custody_gift_to_user",
                side_effect=fake_transfer,
            ),
        ):
            row = withdraw_user_nft(self.owner, "wd-1", recipient="dest")
        self.assertEqual(lock_held_during_transfer["value"], UserNft.STATUS_WITHDRAWING)
        self.assertEqual(row.status, UserNft.STATUS_WITHDRAWN)

    def test_withdraw_finalizes_after_reconcile_race(self):
        from apps.core.nft_inventory import withdraw_user_nft

        def fake_transfer(*, msg_id, to_telegram_id):
            row = UserNft.objects.get(asset__slug="wd-1")
            row.status = UserNft.STATUS_MISSING
            row.save(update_fields=["status"])

        with (
            patch(
                "apps.core.telethon_gifts.resolve_gift_recipient",
                return_value={"telegram_id": 555, "username": "dest"},
            ),
            patch(
                "apps.core.telethon_custody.transfer_custody_gift_to_user",
                side_effect=fake_transfer,
            ),
        ):
            row = withdraw_user_nft(self.owner, "wd-1", recipient="dest")
        self.assertEqual(row.status, UserNft.STATUS_WITHDRAWN)


class NftSaleFeeTests(TestCase):
    def test_default_fee_percent_and_min(self):
        cfg = get_or_create_app_config()
        cfg.nft_sale_fee_percent = Decimal("1.00")
        cfg.nft_sale_fee_min_stars = 1
        cfg.save()
        self.assertEqual(compute_nft_sale_fee_stars(50, cfg=cfg), 1)
        self.assertEqual(compute_nft_sale_seller_net(50, cfg=cfg), 49)
        self.assertEqual(compute_nft_sale_fee_stars(200, cfg=cfg), 2)
        self.assertEqual(compute_nft_sale_seller_net(200, cfg=cfg), 198)
        self.assertEqual(compute_nft_sale_fee_stars(7500, cfg=cfg), 75)
        self.assertEqual(compute_nft_sale_seller_net(7500, cfg=cfg), 7425)

    def test_fee_never_exceeds_gross(self):
        cfg = get_or_create_app_config()
        cfg.nft_sale_fee_percent = Decimal("100")
        cfg.nft_sale_fee_min_stars = 99
        cfg.save()
        self.assertEqual(compute_nft_sale_fee_stars(1, cfg=cfg), 1)
        self.assertEqual(compute_nft_sale_seller_net(1, cfg=cfg), 0)


class NftFacetsTests(TestCase):
    def setUp(self):
        _enable_inventory()
        self.user = User.objects.create_user(username="facets_user", password="x", telegram_id=303)

    def test_facets_from_listed_qs_with_nested_select_related(self):
        ingest_custody_gift(
            slug="facet-gift",
            from_telegram_id=303,
            custody_msg_id=99,
            raw={"title": "Cool Collection", "model": "Neo", "backdrop": "Blue", "symbol": "Star"},
        )
        list_user_nft(self.user, "facet-gift", price_stars=100)

        facets = facets_from_qs(listed_user_nfts_qs())
        self.assertIn("Cool Collection", [row["name"] for row in facets["collections"]])
        self.assertIn("Neo", facets["models"])
        self.assertIn("Blue", facets["backdrops"])
        self.assertIn("Star", facets["symbols"])

    def test_facets_from_inventory_qs_with_nested_select_related(self):
        ingest_custody_gift(
            slug="inv-facet",
            from_telegram_id=303,
            custody_msg_id=100,
            raw={"title": "My Set", "model": "Basic"},
        )

        facets = facets_from_qs(inventory_qs_for_user(self.user))
        self.assertIn("My Set", [row["name"] for row in facets["collections"]])
        self.assertIn("Basic", facets["models"])
