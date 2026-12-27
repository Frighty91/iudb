import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def first_round(apps, schema_editor):
    Round = apps.get_model("core", "Round")
    if not Round.objects.exists():
        Round.objects.create(number=1, name="Runde 1", is_active=True)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0010_sitesettings_bookmarklet_label"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Round",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("number", models.PositiveIntegerField(unique=True, verbose_name="Nummer")),
                ("name", models.CharField(max_length=100, verbose_name="Name")),
                ("started_at", models.DateTimeField(auto_now_add=True, verbose_name="Begonnen")),
                ("is_active", models.BooleanField(default=False, verbose_name="Aktiv")),
                ("approval_required", models.BooleanField(default=False, verbose_name="Freischaltung nötig")),
            ],
            options={"verbose_name": "Runde", "verbose_name_plural": "Runden", "ordering": ["number"]},
        ),
        migrations.CreateModel(
            name="RoundArchive",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Gesichert")),
                ("reason", models.CharField(blank=True, max_length=200, verbose_name="Anlass")),
                ("counts", models.JSONField(blank=True, default=dict, verbose_name="Einträge")),
                ("data", models.TextField(editable=False, verbose_name="Daten (komprimiert)")),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="von",
                    ),
                ),
                (
                    "round",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="archives",
                        to="core.round",
                        verbose_name="Runde",
                    ),
                ),
            ],
            options={
                "verbose_name": "Rundensicherung",
                "verbose_name_plural": "Rundensicherungen",
                "ordering": ["-created_at", "-pk"],
            },
        ),
        migrations.CreateModel(
            name="RoundAccess",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("approved_at", models.DateTimeField(auto_now_add=True, verbose_name="Freigeschaltet")),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="von",
                    ),
                ),
                (
                    "round",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="accesses",
                        to="core.round",
                        verbose_name="Runde",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="round_accesses",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Mitglied",
                    ),
                ),
            ],
            options={
                "verbose_name": "Rundenfreischaltung",
                "verbose_name_plural": "Rundenfreischaltungen",
                "constraints": [models.UniqueConstraint(fields=("round", "user"), name="round_access_unique")],
            },
        ),
        migrations.RunPython(first_round, migrations.RunPython.noop),
    ]
