import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("universe", "0002_galaxy"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="WarSettings",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "spy_green_hours",
                    models.PositiveIntegerField(
                        default=5, help_text="Spionagebericht höchstens so alt: grün", verbose_name="Grün bis (Stunden)"
                    ),
                ),
                (
                    "spy_yellow_hours",
                    models.PositiveIntegerField(
                        default=24, help_text="Höchstens so alt: gelb; älter: rot", verbose_name="Gelb bis (Stunden)"
                    ),
                ),
            ],
            options={
                "verbose_name": "Kriegseinstellungen",
                "verbose_name_plural": "Kriegseinstellungen",
            },
        ),
        migrations.CreateModel(
            name="EnemyPlayer",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("added_at", models.DateTimeField(auto_now_add=True)),
                (
                    "added_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "player",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE, related_name="enemy_mark", to="universe.player"
                    ),
                ),
            ],
            options={
                "verbose_name": "Feind",
                "verbose_name_plural": "Feinde",
                "ordering": ["player__name"],
            },
        ),
    ]
