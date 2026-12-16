from django.db import migrations, models


def grant_playstyle_to_admin(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    Role.objects.filter(is_admin=True).update(can_edit_member_playstyle=True)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0007_roles_and_permissions"),
    ]

    operations = [
        migrations.AddField(
            model_name="role",
            name="can_edit_member_playstyle",
            field=models.BooleanField(default=False, verbose_name="Mitglied bearbeiten: Spielstil"),
        ),
        migrations.AddField(
            model_name="user",
            name="game_rank_color",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Hex-Farbcode für Freitext-Rang, z. B. #2563eb.",
                max_length=7,
                verbose_name="Hintergrundfarbe (Rang)",
            ),
        ),
        migrations.RunPython(grant_playstyle_to_admin, migrations.RunPython.noop),
    ]
