from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("ingest", "0003_paste_source")]

    operations = [
        migrations.AddField(
            model_name="paste",
            name="round",
            field=models.PositiveIntegerField(db_index=True, default=1, verbose_name="Runde"),
        ),
    ]
