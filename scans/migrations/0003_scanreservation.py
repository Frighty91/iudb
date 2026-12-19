from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("scans", "0002_filterpreset"),
    ]

    operations = [
        migrations.CreateModel(
            name="ScanReservation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("expires_at", models.DateTimeField(db_index=True, verbose_name="Gültig bis")),
                (
                    "planet",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="scan_reservation",
                        to="scans.planet",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="scan_reservations",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Reserviert von",
                    ),
                ),
            ],
            options={
                "verbose_name": "Scan-Reservierung",
                "verbose_name_plural": "Scan-Reservierungen",
                "ordering": ["expires_at", "planet__galaxy", "planet__system", "planet__position"],
            },
        ),
    ]
