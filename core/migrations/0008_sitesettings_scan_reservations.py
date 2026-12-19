import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0007_sitesettings_ingest_modes"),
    ]

    operations = [
        migrations.AddField(
            model_name="sitesettings",
            name="max_scan_reservations_per_user",
            field=models.PositiveSmallIntegerField(
                default=20,
                validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(500)],
                verbose_name="Max. Scan-Reservierungen pro Person",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="scan_reservation_days",
            field=models.PositiveSmallIntegerField(
                default=3,
                help_text="Danach verfällt eine Scan-Reservierung automatisch, wenn sie nicht erneuert wird.",
                validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(365)],
                verbose_name="Scan-Reservierung gilt (Tage)",
            ),
        ),
    ]
