from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0006_sitesettings_limits"),
    ]

    operations = [
        migrations.AddField(
            model_name="sitesettings",
            name="allow_ingest_manual",
            field=models.BooleanField(
                default=True,
                help_text="Erlaubt das klassische Einfügen in ein bearbeitbares Textfeld sowie den JSON-Upload.",
                verbose_name="Einfügen: Manuelles Textfeld & Datei-Upload erlauben",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="allow_ingest_clipboard",
            field=models.BooleanField(
                default=True,
                help_text="Erlaubt einen 1-Klick-Button, der den Inhalt der Zwischenablage ohne Bearbeitungsfeld direkt auswertet.",
                verbose_name="Einfügen: Direktes Auswerten aus Zwischenablage erlauben",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="allow_ingest_bookmarklet",
            field=models.BooleanField(
                default=True,
                help_text="Erlaubt ein Browser-Lesezeichen, mit dem Berichte per Klick direkt aus dem Spiel-Tab gesendet werden.",
                verbose_name="Einfügen: Bookmarklet („An iudb senden“) erlauben",
            ),
        ),
    ]
