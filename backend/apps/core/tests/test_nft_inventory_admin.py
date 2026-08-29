"""Tests for manual NFT inventory admin operations."""

from __future__ import annotations

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.core.exceptions import ClientError
from apps.core.models import Asset, BuyOrder, RewardBalance, RewardLedgerEntry, UserNft
from apps.core.nft_inventory import ingest_custody_gift, list_user_nft, reserve_listed_nft
from apps.core.nft_inventory_admin import (
    admin_grant_nft_to_user,
    admin_seize_nft,
    admin_set_nft_frozen,
    admin_transfer_nft,
    assert_user_nft_ops_allowed,
)
from apps.core.rewards import apply_reward_ledger_entry
from apps.core.services import get_or_create_app_config

User = get_user_model()


def _enable_inventory():
    cfg = get_or_create_app_config()
    cfg.nft_inventory_enabled = True
    cfg.save()


class NftInventoryAdminTests(TestCase):
    def setUp(self):
        _enable_inventory()
        self.seller = User.objects.create_user(username="seller", password="x", telegram_id=701)
        self.buyer = User.objects.create_user(username="buyer", password="x", telegram_id=702)
        ingest_custody_gift(slug="adm-1", from_telegram_id=701, custody_msg_id=11)

    def test_freeze_blocks_listing(self):
        row = UserNft.objects.get(asset__slug="adm-1")
        admin_set_nft_frozen(row, frozen=True, admin_username="admin", note="test")
        with self.assertRaises(ClientError) as ctx:
            list_user_nft(self.seller, "adm-1", price_stars=100)
        self.assertEqual(ctx.exception.code, "NFT_FROZEN")

    def test_user_inventory_frozen_blocks_ops(self):
        self.seller.nft_inventory_frozen = True
        self.seller.save(update_fields=["nft_inventory_frozen"])
        with self.assertRaises(ClientError) as ctx:
            assert_user_nft_ops_allowed(self.seller)
        self.assertEqual(ctx.exception.code, "NFT_INVENTORY_FROZEN")

    def test_reward_balance_frozen_blocks_debit(self):
        apply_reward_ledger_entry(
            user=self.seller,
            entry_type=RewardLedgerEntry.CREDIT,
            amount=Decimal("50"),
            reason=RewardLedgerEntry.REASON_ADMIN_ADJUST,
            idempotency_key="seed:seller",
        )
        self.seller.reward_balance_frozen = True
        self.seller.save(update_fields=["reward_balance_frozen"])
        with self.assertRaises(ClientError) as ctx:
            apply_reward_ledger_entry(
                user=self.seller,
                entry_type=RewardLedgerEntry.DEBIT,
                amount=Decimal("10"),
                reason=RewardLedgerEntry.REASON_ORDER_NFT,
                idempotency_key="debit:test",
            )
        self.assertEqual(ctx.exception.code, "REWARD_BALANCE_FROZEN")

    def test_admin_transfer_and_seize(self):
        row = UserNft.objects.get(asset__slug="adm-1")
        admin_transfer_nft(row, to_user=self.buyer, admin_username="admin", note="move")
        row.refresh_from_db()
        self.assertEqual(row.owner_id, self.buyer.id)
        self.assertEqual(row.status, UserNft.STATUS_IN_INVENTORY)

        admin_seize_nft(row, admin_username="admin", note="seize")
        row.refresh_from_db()
        self.assertIsNone(row.owner_id)

        admin_grant_nft_to_user(slug="adm-1", to_user=self.seller, admin_username="admin", note="grant")
        row.refresh_from_db()
        self.assertEqual(row.owner_id, self.seller.id)

    def test_admin_transfer_rejected_when_reserved(self):
        list_user_nft(self.seller, "adm-1", price_stars=100)
        nft_asset = Asset.objects.get(symbol="NFT")
        order = BuyOrder.objects.create(
            user=self.buyer,
            asset=nft_asset,
            number=920001,
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            amount_crypto=Decimal("100"),
            recipient="buyer",
            destination_address="buyer",
            fiat_currency="UZS",
            amount_fiat=Decimal("0"),
            amount_usdt_cost=Decimal("0"),
            amount_usdt_charged=Decimal("0"),
            margin_percent=0,
            idempotency_key="adm-rsv",
            metadata={"product_type": "nft", "nft_slug": "adm-1", "inventory": True},
            stonfi_raw={"nft": {"slug": "adm-1", "inventory": True}},
        )
        reserve_listed_nft(slug="adm-1", order=order, expected_price_stars=100)
        row = UserNft.objects.get(asset__slug="adm-1")
        with self.assertRaises(ClientError) as ctx:
            admin_transfer_nft(row, to_user=self.buyer, admin_username="admin")
        self.assertEqual(ctx.exception.code, "NFT_RESERVED")

    def test_admin_grant_rejected_when_owned_by_other(self):
        row = UserNft.objects.get(asset__slug="adm-1")
        with self.assertRaises(ClientError) as ctx:
            admin_grant_nft_to_user(slug="adm-1", to_user=self.buyer, admin_username="admin")
        self.assertEqual(ctx.exception.code, "NFT_OWNED")
        row.refresh_from_db()
        self.assertEqual(row.owner_id, self.seller.id)

    def test_frozen_nft_hidden_from_marketplace_query(self):
        from apps.core.nft_inventory import listed_user_nfts_qs

        list_user_nft(self.seller, "adm-1", price_stars=100)
        self.assertEqual(listed_user_nfts_qs().filter(asset__slug="adm-1").count(), 1)
        row = UserNft.objects.get(asset__slug="adm-1")
        admin_set_nft_frozen(row, frozen=True, admin_username="admin")
        self.assertEqual(listed_user_nfts_qs().filter(asset__slug="adm-1").count(), 0)
