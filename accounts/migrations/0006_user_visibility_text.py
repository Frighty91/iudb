from django.db import migrations, models

def _reset_old_integer_values(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("UPDATE accounts_user SET visibility_range = '' WHERE visibility_range IS NULL OR typeof(visibility_range) = 'integer'")

class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_user_visibility"),
    ]

    operations = [
        migrations.AlterField(
            model_name="user",
            name="visibility_range",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Sichtbereich im Universum, z. B. 3:84 bis 3:110 (wird bei Angeboten und Mitgliedern angezeigt).",
                max_length=60,
                verbose_name="Sichtweite",
            ),
        ),
        migrations.RunPython(_reset_old_integer_values, migrations.RunPython.noop),
    ]
