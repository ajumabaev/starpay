import secrets
import string
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def generate_referral_codes(apps, schema_editor):
    User = apps.get_model('users', 'User')
    alphabet = string.ascii_letters + string.digits
    for user in User.objects.filter(models.Q(referral_code='') | models.Q(referral_code__isnull=True)):
        while True:
            # Mirror the logic from User.save()
            code = ''.join(secrets.choice(alphabet) for _ in range(12))
            has_letter = any(c.isalpha() for c in code)
            has_number = any(c.isdigit() for c in code)
            if has_letter and has_number:
                if not User.objects.filter(referral_code=code).exists():
                    user.referral_code = code
                    user.save()
                    break


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='referral_code',
            field=models.CharField(blank=True, db_index=True, max_length=12, verbose_name='Referral Code', null=True),
        ),
        migrations.RunPython(generate_referral_codes, reverse_code=migrations.RunPython.noop),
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
