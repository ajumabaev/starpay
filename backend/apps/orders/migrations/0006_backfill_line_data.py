"""
Data migration: backfill Line.data from legacy recipient_username / recipient_address fields.

For every existing Line where data == {} (i.e. not yet populated):
  - Star product: data = {recipient_username: ..., recipient_address: ...}
  - TON product:  data = {recipient_address: ...}

Safe to run multiple times (skips rows where data is already non-empty).
"""
from django.db import migrations


def backfill_line_data(apps, schema_editor):
    Line = apps.get_model('orders', 'Line')
    Product = apps.get_model('products', 'Product')

    lines_to_update = []

    for line in Line.objects.select_related('product').filter(data={}):
        product_type = line.product.type if line.product_id else None

        if product_type == 'star' and line.recipient_username:
            line.data = {
                'recipient_username': line.recipient_username,
                'recipient_address': line.recipient_address or '',
            }
            lines_to_update.append(line)

        elif product_type == 'ton' and line.recipient_address:
            line.data = {
                'recipient_address': line.recipient_address,
            }
            lines_to_update.append(line)

    if lines_to_update:
        Line.objects.bulk_update(lines_to_update, ['data'])


def undo_backfill(apps, schema_editor):
    # Reversing: clear data for rows that only have the auto-populated keys
    Line = apps.get_model('orders', 'Line')
    STAR_KEYS = {'recipient_username', 'recipient_address'}
    TON_KEYS = {'recipient_address'}

    lines_to_clear = []
    for line in Line.objects.exclude(data={}):
        keys = frozenset(line.data.keys())
        if keys == STAR_KEYS or keys == TON_KEYS:
            line.data = {}
            lines_to_clear.append(line)

    if lines_to_clear:
        Line.objects.bulk_update(lines_to_clear, ['data'])


class Migration(migrations.Migration):

    dependencies = [
        ('orders', '0005_line_quantity_decimal'),
        ('products', '0002_product_type_starproductconfig_tonproductconfig'),
    ]

    operations = [
        migrations.RunPython(backfill_line_data, reverse_code=undo_backfill),
    ]
