from django.db import migrations, models

class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0004_play_style.py"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="visibility_range",
            field=models.PositiveSmallIntegerField(
                blank=True,
                help_text="Handels- bzw. Transportsichtweite in Systemen (wird bei Angeboten und Mitgliedern angezeigt).",
                null=True,
                verbose_name="Sichtweite (Systeme)",
            ),
        ),
    ]
