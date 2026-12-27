import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def from_audit_log(apps, schema_editor):
    """Take over the newest visibility bonus per member and planet from the audit log."""
    AuditEvent = apps.get_model("accounts", "AuditEvent")
    VisionBonus = apps.get_model("economy", "VisionBonus")
    latest = {}
    for event in AuditEvent.objects.filter(action="planet.vision_bonus", user__isnull=False).order_by("pk"):
        data = event.data or {}
        parts = str(data.get("coords", "")).split(":")
        if len(parts) != 3 or not all(p.strip().isdigit() for p in parts):
            continue
        try:
            bonus = int(data.get("bonus", 0))
        except (TypeError, ValueError):
            continue
        latest[(event.user_id, *map(int, parts))] = bonus
    for (user_id, galaxy, system, position), bonus in latest.items():
        VisionBonus.objects.create(user_id=user_id, galaxy=galaxy, system=system, position=position, bonus=bonus)


class Migration(migrations.Migration):
    dependencies = [
        ("economy", "0002_fix_vv4a_bunker"),
        ("accounts", "0018_user_home_planet_auto"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="VisionBonus",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("galaxy", models.PositiveSmallIntegerField(verbose_name="Galaxie")),
                ("system", models.PositiveSmallIntegerField(verbose_name="System")),
                ("position", models.PositiveSmallIntegerField(verbose_name="Position")),
                ("bonus", models.IntegerField(default=0, verbose_name="Sichtweite-Bonus")),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="vision_bonuses",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Mitglied",
                    ),
                ),
            ],
            options={
                "verbose_name": "Sichtweite-Bonus",
                "verbose_name_plural": "Sichtweite-Boni",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("user", "galaxy", "system", "position"), name="vision_bonus_unique"
                    )
                ],
            },
        ),
        migrations.RunPython(from_audit_log, migrations.RunPython.noop),
    ]
