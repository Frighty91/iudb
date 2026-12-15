from django.db import migrations, models

def _add_visibility_if_missing(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("PRAGMA table_info(accounts_user)")
        cols = {row[1] for row in cursor.fetchall()}
        if "visibility_range" not in cols:
            cursor.execute("ALTER TABLE accounts_user ADD COLUMN visibility_range integer NULL")

class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0004_play_style"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(_add_visibility_if_missing, migrations.RunPython.noop),
            ],
            state_operations=[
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
            ],
        ),
    ]

