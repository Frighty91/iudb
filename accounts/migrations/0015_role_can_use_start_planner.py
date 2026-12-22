from django.db import migrations, models


def grant_admin_roles(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    Role.objects.filter(is_admin=True).update(can_use_start_planner=True)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0014_rename_placeholder2_label"),
    ]

    operations = [
        migrations.AddField(
            model_name="role",
            name="can_use_start_planner",
            field=models.BooleanField(default=False, verbose_name="Startplaner nutzen"),
        ),
        migrations.RunPython(grant_admin_roles, migrations.RunPython.noop),
    ]
