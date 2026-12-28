import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("techtree", "0009_drop_similar_placeholders"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="SavedPlan",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=60, verbose_name="Titel")),
                (
                    "kind",
                    models.CharField(
                        choices=[("projekt", "Projekt"), ("einstellungen", "Einstellungen"), ("liste", "Bauliste")],
                        default="projekt",
                        max_length=20,
                        verbose_name="Art",
                    ),
                ),
                ("data", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Angelegt")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="Gespeichert")),
                (
                    "owner",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="saved_plans",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Ersteller",
                    ),
                ),
            ],
            options={
                "verbose_name": "Gespeicherte Planung",
                "verbose_name_plural": "Gespeicherte Planungen",
                "ordering": ["-updated_at"],
                "constraints": [models.UniqueConstraint(fields=("owner", "title"), name="saved_plan_unique_title")],
            },
        ),
    ]
