from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("ingest", "0002_paste_text_zlib"),
    ]

    operations = [
        migrations.AddField(
            model_name="paste",
            name="source",
            field=models.CharField(blank=True, default="", max_length=100, verbose_name="Quelle"),
        ),
    ]
