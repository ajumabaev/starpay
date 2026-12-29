from django.db import migrations, models
import django.db.models.deletion


_SNAPSHOT_UPDATE_FIELDS = (
    "snapshot_taken_at",
    "snapshot_telegram_gift_id",
    "snapshot_star_count",
    "snapshot_title_en",
    "snapshot_title_ru",
    "snapshot_title_uz",
    "snapshot_is_animated",
    "snapshot_media_revision",
    "snapshot_preview_url",
    "snapshot_thumb_url",
    "snapshot_animated_url",
)


def backfill_giveaway_prize_catalog_snapshots(apps, schema_editor):
    GiveawayPrize = apps.get_model("core", "GiveawayPrize")
    from django.utils import timezone

    from apps.core.gift_media_proxy import resolve_gift_snapshot_media_urls

    now = timezone.now()
    batch: list = []
    qs = (
        GiveawayPrize.objects.filter(
            giveaway__status__in=("completed", "cancelled"),
            snapshot_taken_at__isnull=True,
        )
        .select_related("telegram_gift")
        .order_by("pk")
    )
    for prize in qs.iterator(chunk_size=200):
        gift = prize.telegram_gift
        gift_id = (getattr(gift, "gift_id", None) or "")[:64]
        rev_id = getattr(gift, "media_revision_id", None)
        media = resolve_gift_snapshot_media_urls(
            telegram_gift_id=gift_id,
            media_revision_id=str(rev_id) if rev_id else None,
        )
        prize.snapshot_taken_at = now
        prize.snapshot_telegram_gift_id = gift_id
        prize.snapshot_star_count = int(gift.star_count) if gift is not None else None
        prize.snapshot_title_en = ((gift.title_en if gift is not None else "") or "")[:128]
        prize.snapshot_title_ru = ((gift.title_ru if gift is not None else "") or "")[:128]
        prize.snapshot_title_uz = ((gift.title_uz if gift is not None else "") or "")[:128]
        prize.snapshot_is_animated = bool(gift.is_animated) if gift is not None else None
        prize.snapshot_media_revision_id = rev_id
        prize.snapshot_preview_url = (media.get("preview_url") or "")[:512]
        prize.snapshot_thumb_url = (media.get("thumb_url") or "")[:512]
        prize.snapshot_animated_url = (media.get("animated_url") or "")[:512]
        batch.append(prize)
        if len(batch) >= 200:
            GiveawayPrize.objects.bulk_update(batch, list(_SNAPSHOT_UPDATE_FIELDS))
            batch = []
    if batch:
        GiveawayPrize.objects.bulk_update(batch, list(_SNAPSHOT_UPDATE_FIELDS))


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0117_account_ops_payment"),
    ]

    operations = [
        migrations.AddField(
            model_name="giveawayprize",
            name="snapshot_taken_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="giveawayprize",
            name="snapshot_telegram_gift_id",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="giveawayprize",
            name="snapshot_star_count",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="giveawayprize",
            name="snapshot_title_en",
            field=models.CharField(blank=True, default="", max_length=128),
        ),
        migrations.AddField(
            model_name="giveawayprize",
            name="snapshot_title_ru",
            field=models.CharField(blank=True, default="", max_length=128),
        ),
        migrations.AddField(
            model_name="giveawayprize",
            name="snapshot_title_uz",
            field=models.CharField(blank=True, default="", max_length=128),
        ),
        migrations.AddField(
            model_name="giveawayprize",
            name="snapshot_is_animated",
            field=models.BooleanField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="giveawayprize",
            name="snapshot_media_revision",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="core.giftmediarevision",
            ),
        ),
        migrations.AddField(
            model_name="giveawayprize",
            name="snapshot_preview_url",
            field=models.CharField(blank=True, default="", max_length=512),
        ),
        migrations.AddField(
            model_name="giveawayprize",
            name="snapshot_thumb_url",
            field=models.CharField(blank=True, default="", max_length=512),
        ),
        migrations.AddField(
            model_name="giveawayprize",
            name="snapshot_animated_url",
            field=models.CharField(blank=True, default="", max_length=512),
        ),
        migrations.RunPython(
            backfill_giveaway_prize_catalog_snapshots,
            migrations.RunPython.noop,
        ),
    ]
