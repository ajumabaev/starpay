from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0005_alter_user_referral_code'),
    ]

    operations = [
        migrations.AlterField(
            model_name='user',
            name='language',
            field=models.CharField(
                blank=True,
                choices=[('ru', 'Russian'), ('uz', 'Uzbek'), ('en', 'English')],
                default=None,
                max_length=10,
                null=True,
                verbose_name='Language',
            ),
        ),
    ]
