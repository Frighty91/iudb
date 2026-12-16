import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0005_sitesettings_guests_see_economy"),
    ]

    operations = [
        migrations.AddField(
            model_name="sitesettings",
            name="max_offers_per_user",
            field=models.PositiveSmallIntegerField(
                default=5,
                validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(100)],
                verbose_name="Max. Angebote pro Person",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="max_orders_per_user",
            field=models.PositiveSmallIntegerField(
                default=5,
                validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(100)],
                verbose_name="Max. Bestellungen pro Person",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="max_reservations_per_user",
            field=models.PositiveSmallIntegerField(
                default=3,
                validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(100)],
                verbose_name="Max. Planetenreservierungen pro Person",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="parser_history_limit",
            field=models.PositiveSmallIntegerField(
                default=50,
                validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(1000)],
                verbose_name="Anzahl Parsereinträge in Parserhistorie",
            ),
        ),
    ]
