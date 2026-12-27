from django.db import migrations


class Migration(migrations.Migration):
    """The planet rating (points, tiers) is removed (user, 2026-12-27)."""

    dependencies = [("core", "0012_round_approval")]

    operations = [
        migrations.RemoveField(model_name="sitesettings", name="rating_very_good_points"),
        migrations.RemoveField(model_name="sitesettings", name="rating_medium_points"),
        migrations.RemoveField(model_name="sitesettings", name="rating_moon_points"),
        migrations.RemoveField(model_name="sitesettings", name="rating_special_points"),
    ]
