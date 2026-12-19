import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0012_profile_choices_and_visibility"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="assigned_fleeter",
            field=models.ForeignKey(
                blank=True,
                help_text="Wird in der Mitgliederliste neben dem Spielstil angezeigt.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="assigned_members",
                to=settings.AUTH_USER_MODEL,
                verbose_name="Zugeordneter Fleeter",
            ),
        ),
        migrations.AlterField(
            model_name="role",
            name="can_edit_member_playstyle",
            field=models.BooleanField(
                default=False,
                verbose_name="Mitglied bearbeiten: Spielstil, Zugeordneter Fleeter und Staatsform",
            ),
        ),
    ]
