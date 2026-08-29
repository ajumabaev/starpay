# Generated for NFT custody marketplace (NftAsset / UserNft + flags)

import uuid
from decimal import Decimal

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0043_stars_volume_max_percent"),
    ]

    operations = [
        migrations.AddField(
            model_name="appconfigsingleton",
            name="nft_inventory_enabled",
            field=models.BooleanField(
                default=False,
                help_text="Enable user NFT inventory + marketplace (custody account required).",
            ),
        ),
        migrations.AddField(
            model_name="appconfigsingleton",
            name="nft_custody_use_gift_ops_account",
            field=models.BooleanField(
                default=True,
                help_text=(
                    "When True, NFT custody (deposits/withdraws) uses the gift-ops session "
                    "(or monitor when gifts_use_monitor_account is on). When False, use a "
                    "dedicated Account with nft_custody=True."
                ),
            ),
        ),
        migrations.AddField(
            model_name="account",
            name="nft_custody",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "Dedicated custody session that holds user-deposited collectible NFTs "
                    "(ignored when App Config reuses gift-ops for custody)."
                ),
            ),
        ),
        migrations.CreateModel(
            name="NftAsset",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("slug", models.CharField(db_index=True, max_length=128, unique=True)),
                ("base_gift_id", models.BigIntegerField(db_index=True, default=0)),
                ("num", models.PositiveIntegerField(default=0)),
                ("title", models.CharField(blank=True, default="", max_length=256)),
                ("collection_name", models.CharField(blank=True, default="", max_length=256)),
                ("model", models.CharField(blank=True, default="", max_length=128)),
                ("backdrop", models.CharField(blank=True, default="", max_length=128)),
                ("symbol", models.CharField(blank=True, default="", max_length=128)),
                ("attributes_json", models.JSONField(blank=True, default=dict)),
                ("telegram_url", models.URLField(blank=True, default="")),
                ("custody_msg_id", models.BigIntegerField(blank=True, default=None, null=True)),
                ("raw_json", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "backdrop_ref",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="owned_assets",
                        to="core.nftgiftbackdrop",
                    ),
                ),
                (
                    "catalog_listing",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="core.collectiblegiftlisting",
                    ),
                ),
                (
                    "collection_ref",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="owned_assets",
                        to="core.nftgiftcollection",
                    ),
                ),
                (
                    "media_revision",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="core.collectiblemediarevision",
                    ),
                ),
                (
                    "model_ref",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="owned_assets",
                        to="core.nftgiftmodel",
                    ),
                ),
                (
                    "symbol_ref",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="owned_assets",
                        to="core.nftgiftsymbol",
                    ),
                ),
            ],
            options={
                "verbose_name": "NFT asset",
                "verbose_name_plural": "NFT assets",
                "ordering": ["slug"],
            },
        ),
        migrations.CreateModel(
            name="UserNft",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending_claim", "Pending claim"),
                            ("in_inventory", "In inventory"),
                            ("listed", "Listed"),
                            ("reserved", "Reserved"),
                            ("withdrawn", "Withdrawn"),
                            ("missing", "Missing from custody"),
                        ],
                        db_index=True,
                        default="pending_claim",
                        max_length=24,
                    ),
                ),
                (
                    "list_price_uzs",
                    models.DecimalField(decimal_places=2, default=Decimal("0"), max_digits=18),
                ),
                ("pre_reserve_status", models.CharField(blank=True, default="", max_length=24)),
                (
                    "deposited_from_telegram_id",
                    models.BigIntegerField(blank=True, db_index=True, null=True),
                ),
                ("deposited_at", models.DateTimeField(blank=True, null=True)),
                ("listed_at", models.DateTimeField(blank=True, null=True)),
                ("withdrawn_at", models.DateTimeField(blank=True, null=True)),
                ("admin_note", models.TextField(blank=True, default="")),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "asset",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="ownership",
                        to="core.nftasset",
                    ),
                ),
                (
                    "owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="owned_nfts",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "reserved_order",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="reserved_nfts",
                        to="core.buyorder",
                    ),
                ),
            ],
            options={
                "verbose_name": "User NFT",
                "verbose_name_plural": "User NFTs",
                "ordering": ["-updated_at"],
            },
        ),
        migrations.AddIndex(
            model_name="usernft",
            index=models.Index(fields=["status", "list_price_uzs"], name="core_usernf_status_0c1a2b_idx"),
        ),
        migrations.AddIndex(
            model_name="usernft",
            index=models.Index(fields=["owner", "status"], name="core_usernf_owner_i_3d4e5f_idx"),
        ),
        migrations.AddIndex(
            model_name="usernft",
            index=models.Index(
                fields=["deposited_from_telegram_id", "status"],
                name="core_usernf_deposit_6a7b8c_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="usernft",
            constraint=models.UniqueConstraint(
                condition=models.Q(("reserved_order__isnull", False)),
                fields=("reserved_order",),
                name="usernft_unique_reserved_order",
            ),
        ),
    ]
