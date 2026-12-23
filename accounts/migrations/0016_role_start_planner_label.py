from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0015_role_can_use_start_planner"),
    ]

    operations = [
        migrations.AlterField(
            model_name="role",
            name="can_use_start_planner",
            field=models.BooleanField(default=False, verbose_name="Zielplaner nutzen"),
        ),
    ]
