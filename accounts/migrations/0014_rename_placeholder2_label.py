from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0013_user_assigned_fleeter"),
    ]

    operations = [
        migrations.AlterField(
            model_name="role",
            name="can_view_admin_placeholder2",
            field=models.BooleanField(default=False, verbose_name="Admin: Rankingauswertung"),
        ),
    ]
