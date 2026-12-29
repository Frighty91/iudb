import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0015_sitesettings_profile_choices"),
    ]

    operations = [
        migrations.AddField(
            model_name="sitesettings",
            name="parser_age_color_1",
            field=models.CharField(default="#22c55e", max_length=7, verbose_name="Parserstände: Farbe Stufe 1"),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="parser_age_hours_1",
            field=models.PositiveIntegerField(
                default=24,
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(8760),
                ],
                verbose_name="Parserstände: Stufe 1 bis (Stunden)",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="parser_age_color_2",
            field=models.CharField(default="#eab308", max_length=7, verbose_name="Parserstände: Farbe Stufe 2"),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="parser_age_hours_2",
            field=models.PositiveIntegerField(
                default=72,
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(8760),
                ],
                verbose_name="Parserstände: Stufe 2 bis (Stunden)",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="parser_age_color_3",
            field=models.CharField(
                default="#ef4444", max_length=7, verbose_name="Parserstände: Farbe Stufe 3 (älter)"
            ),
        ),
    ]
