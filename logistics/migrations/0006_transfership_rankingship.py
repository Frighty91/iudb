import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("logistics", "0005_treasuryentry"),
        ("techtree", "0005_merge_internal_ship_names"),
    ]

    operations = [
        migrations.CreateModel(
            name="TransferShip",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ship_name", models.CharField(max_length=150, verbose_name="Schiffstyp")),
                ("count", models.PositiveIntegerField(default=0, verbose_name="Anzahl")),
                (
                    "ship",
                    models.ForeignKey(
                        blank=True,
                        help_text="Das Schiff aus dem Techtree, falls der Name eindeutig passt.",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="techtree.techitem",
                        verbose_name="Schiff",
                    ),
                ),
                (
                    "transfer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="ships", to="logistics.transfer"
                    ),
                ),
            ],
            options={
                "verbose_name": "übergebenes Schiff",
                "verbose_name_plural": "übergebene Schiffe",
                "ordering": ["ship_name"],
                "constraints": [
                    models.UniqueConstraint(fields=("transfer", "ship_name"), name="transfership_unique_name")
                ],
            },
        ),
        migrations.CreateModel(
            name="RankingShip",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("included", models.BooleanField(default=False, verbose_name="im Ranking berücksichtigen")),
                (
                    "credits",
                    models.PositiveBigIntegerField(
                        blank=True, help_text="Leer: Creditkosten aus dem Techtree.", null=True, verbose_name="Creditkosten"
                    ),
                ),
                (
                    "ship",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="ranking_setting",
                        to="techtree.techitem",
                        verbose_name="Schiff",
                    ),
                ),
            ],
            options={
                "verbose_name": "Schiff im Transfer-Ranking",
                "verbose_name_plural": "Schiffe im Transfer-Ranking",
            },
        ),
    ]
