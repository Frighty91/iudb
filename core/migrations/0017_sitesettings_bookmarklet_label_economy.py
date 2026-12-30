# Written by hand on 2026-12-30 (label of the bookmarklet setting only)

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0016_sitesettings_parser_age"),
    ]

    operations = [
        migrations.AlterField(
            model_name="sitesettings",
            name="allow_ingest_bookmarklet",
            field=models.BooleanField(
                default=True,
                help_text=(
                    "Erlaubt ein Browser-Lesezeichen, mit dem Berichte per Klick direkt aus dem Spiel-Tab gesendet werden."
                ),
                verbose_name="Einfügen: Bookmarklets („Aktuelle Seite senden“, „Planetenübersicht/Gebäude/Forschung/Wirtschaft senden“) erlauben",
            ),
        ),
    ]
