from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0011_absences"),
    ]

    operations = [
        migrations.AlterField(
            model_name="role",
            name="can_edit_member_homeplanet",
            field=models.BooleanField(default=False, verbose_name="Mitglied bearbeiten: Heimatplanet und Sichtweite"),
        ),
        migrations.AlterField(
            model_name="role",
            name="can_edit_member_playstyle",
            field=models.BooleanField(default=False, verbose_name="Mitglied bearbeiten: Spielstil und Staatsform"),
        ),
        migrations.AlterField(
            model_name="role",
            name="can_view_admin_placeholder1",
            field=models.BooleanField(default=False, verbose_name="Admin: Profile und Auswahlmöglichkeiten"),
        ),
        migrations.AlterField(
            model_name="user",
            name="game_rank",
            field=models.CharField(blank=True, help_text="Nur Info für den Stand in der Allianz.", max_length=20, verbose_name="Rang im Spiel"),
        ),
        migrations.AlterField(
            model_name="user",
            name="play_style",
            field=models.CharField(blank=True, help_text="Wird in der Mitgliederliste angezeigt.", max_length=30, verbose_name="Spielstil"),
        ),
        migrations.AlterField(
            model_name="user",
            name="visibility_range",
            field=models.CharField(blank=True, default="", help_text="Sichtbereich im Universum, z. B. 3:84 bis 3:110 (wird bei Angeboten und Mitgliedern angezeigt).", max_length=120, verbose_name="Sichtweite"),
        ),
        migrations.AddField(
            model_name="user",
            name="auto_visibility",
            field=models.BooleanField(default=True, help_text="Berechnet die Sichtweite automatisch aus eigenen Planeten und Sichtweite-Gebäuden.", verbose_name="Automatische Sichtweite"),
        ),
        migrations.AddField(
            model_name="user",
            name="auto_visibility_range",
            field=models.CharField(blank=True, default="", max_length=120, verbose_name="Automatisch berechnete Sichtweite"),
        ),
        migrations.AddField(
            model_name="user",
            name="government",
            field=models.CharField(blank=True, default="", help_text="Wird in der Mitgliederliste angezeigt.", max_length=30, verbose_name="Staatsform"),
        ),
    ]
