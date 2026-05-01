import secrets
import string
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def generate_referral_codes(apps, schema_editor):
    User = apps.get_model('users', 'User')
    db_alias = schema_editor.connection.alias
    alphabet = string.ascii_letters + string.digits
    
    # We check all users to ensure every single one has a unique referral code
    users = User.objects.using(db_alias).all()
    print(f"\n[MIGRATION DEBUG] Scanning {users.count()} users for missing referral codes...")
    
    count = 0
    for user in users:
        if not user.referral_code:
            while True:
                code = ''.join(secrets.choice(alphabet) for _ in range(12))
                has_letter = any(c.isalpha() for c in code)
                has_number = any(c.isdigit() for c in code)
                if has_letter and has_number:
                    if not User.objects.using(db_alias).filter(referral_code=code).exists():
                        # Using update() to bypass any custom save() logic and ensure direct DB write
                        User.objects.using(db_alias).filter(pk=user.pk).update(referral_code=code)
                        count += 1
                        break
    print(f"[MIGRATION DEBUG] Assigned new unique codes to {count} users.\n")


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='referral_code',
            field=models.CharField(blank=True, max_length=12, verbose_name='Referral Code', null=True),
        ),
        migrations.RunPython(generate_referral_codes, reverse_code=migrations.RunPython.noop),
        # Safely cleanup any stale indexes from previous failed migration attempts
        migrations.RunSQL("DROP INDEX IF EXISTS users_referral_code_b8dfad32_like;"),
        migrations.RunSQL("DROP INDEX IF EXISTS users_referral_code_key;"),
        migrations.AlterField(
            model_name='user',
            name='referral_code',
            field=models.CharField(blank=True, db_index=True, max_length=12, unique=True, verbose_name='Referral Code', default=''),
        ),
        migrations.AddField(
            model_name='user',
            name='referred_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='invited_users', to=settings.AUTH_USER_MODEL, verbose_name='Referred By'),
        ),
    ]
