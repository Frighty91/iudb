from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0017_role_can_war")]

    operations = [
        migrations.AddField(
            model_name="user",
            name="home_planet_auto",
            field=models.BooleanField(default=True, verbose_name="Heimatplanet automatisch"),
        ),
        migrations.AddField(
            model_name="user",
            name="auto_home_planet",
            field=models.CharField(
                blank=True, default="", max_length=20, verbose_name="Automatisch erkannter Heimatplanet"
            ),
        ),
    ]
