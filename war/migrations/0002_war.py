import django.db.models.deletion
from django.db import migrations, models
from django.utils import timezone


def open_running_wars(apps, schema_editor):
    """Alliances already at war get an open war from their "Beziehung seit" date."""
    Alliance = apps.get_model("universe", "Alliance")
    War = apps.get_model("war", "War")
    for alliance in Alliance.objects.filter(status="war"):
        War.objects.create(alliance=alliance, started_at=alliance.status_since or timezone.now())


class Migration(migrations.Migration):
    dependencies = [
        ("universe", "0002_galaxy"),
        ("war", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="War",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("started_at", models.DateTimeField(verbose_name="Beginn")),
                ("ended_at", models.DateTimeField(blank=True, null=True, verbose_name="Ende")),
                (
                    "direction",
                    models.CharField(
                        blank=True,
                        choices=[("", "unbekannt"), ("out", "von uns erklärt"), ("in", "gegen uns erklärt")],
                        default="",
                        max_length=3,
                        verbose_name="Kriegserklärung",
                    ),
                ),
                (
                    "alliance",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="wars", to="universe.alliance"
                    ),
                ),
            ],
            options={
                "verbose_name": "Krieg",
                "verbose_name_plural": "Kriege",
                "ordering": ["-started_at"],
            },
        ),
        migrations.RunPython(open_running_wars, migrations.RunPython.noop),
    ]
