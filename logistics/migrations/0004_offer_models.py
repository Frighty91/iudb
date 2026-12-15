import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("logistics", "0003_order_recurring"),
        ("techtree", "0002_techitem_game_id"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Offer",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("origin", models.CharField(blank=True, max_length=20, verbose_name="Startplanet")),
                ("note", models.TextField(blank=True, verbose_name="Notiz")),
                (
                    "status",
                    models.CharField(
                        choices=[("open", "offen"), ("done", "abgeschlossen"), ("cancelled", "storniert")],
                        db_index=True,
                        default="open",
                        max_length=10,
                        verbose_name="Status",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Erstellt")),
                ("closed_at", models.DateTimeField(blank=True, null=True, verbose_name="Abgeschlossen")),
                (
                    "provider",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="offers",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Anbieter",
                    ),
                ),
            ],
            options={
                "verbose_name": "Angebot",
                "verbose_name_plural": "Angebote",
                "ordering": ["-created_at"],
            },
        ),
        migrations.CreateModel(
            name="OfferLine",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("quantity", models.PositiveBigIntegerField(verbose_name="Menge")),
                (
                    "offer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="lines", to="logistics.offer"
                    ),
                ),
                (
                    "resource",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to="techtree.resource",
                        verbose_name="Ressource",
                    ),
                ),
                (
                    "ship",
                    models.ForeignKey(
                        blank=True,
                        limit_choices_to={"kind": "ship"},
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to="techtree.techitem",
                        verbose_name="Schiff",
                    ),
                ),
            ],
            options={
                "verbose_name": "Angebotsposten",
                "verbose_name_plural": "Angebotsposten",
                "ordering": ["ship", "resource__order", "pk"],
            },
        ),
        migrations.CreateModel(
            name="OfferClaim",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("recipient_name", models.CharField(max_length=100, verbose_name="Empfänger (an wen)")),
                ("target", models.CharField(max_length=20, verbose_name="Zielkoordinaten (wohin)")),
                ("quantity", models.PositiveBigIntegerField(verbose_name="Menge")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Angenommen am")),
                (
                    "claimer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="offer_claims",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Angenommen von",
                    ),
                ),
                (
                    "line",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="claims", to="logistics.offerline"
                    ),
                ),
            ],
            options={
                "verbose_name": "Angebotsannahme",
                "verbose_name_plural": "Angebotsannahmen",
                "ordering": ["-created_at", "-pk"],
            },
        ),
    ]
