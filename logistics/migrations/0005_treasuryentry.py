import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ingest", "0003_paste_source"),
        ("logistics", "0004_offer_models"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="TreasuryEntry",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "kind",
                    models.CharField(
                        choices=[("tax", "Allianzsteuer"), ("deposit", "Einzahlung"), ("payout", "Auszahlung")],
                        max_length=10,
                        verbose_name="Art",
                    ),
                ),
                ("booked_at", models.DateTimeField(db_index=True, verbose_name="Zeit")),
                (
                    "actor_name",
                    models.CharField(
                        help_text="Einzahler bzw. auszahlender Spieler.", max_length=100, verbose_name="Spieler"
                    ),
                ),
                ("recipient_name", models.CharField(blank=True, max_length=100, verbose_name="Empfänger")),
                ("amount", models.DecimalField(decimal_places=6, max_digits=20, verbose_name="Betrag")),
                (
                    "balance",
                    models.DecimalField(
                        blank=True, decimal_places=6, max_digits=20, null=True, verbose_name="Kassenstand danach"
                    ),
                ),
                (
                    "actor",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "paste",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="ingest.paste",
                    ),
                ),
                (
                    "recipient",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Buchung der Allianzkasse",
                "verbose_name_plural": "Buchungen der Allianzkasse",
                "ordering": ["-booked_at", "-pk"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("kind", "booked_at", "actor_name", "recipient_name", "amount", "balance"),
                        name="treasuryentry_unique_booking",
                    )
                ],
            },
        ),
    ]
