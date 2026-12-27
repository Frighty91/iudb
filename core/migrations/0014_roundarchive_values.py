from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0013_remove_rating")]

    operations = [
        migrations.AddField(
            model_name="roundarchive",
            name="values",
            field=models.JSONField(blank=True, default=dict, verbose_name="Einstellungen der Runde"),
        ),
    ]
