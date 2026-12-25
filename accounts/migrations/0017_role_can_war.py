from django.db import migrations, models


def grant_admin_roles(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    Role.objects.filter(is_admin=True).update(can_war=True)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0016_role_start_planner_label"),
    ]

    operations = [
        migrations.AddField(
            model_name="role",
            name="can_war",
            field=models.BooleanField(default=False, verbose_name="Kriegsfunktionen"),
        ),
        migrations.RunPython(grant_admin_roles, migrations.RunPython.noop),
    ]
