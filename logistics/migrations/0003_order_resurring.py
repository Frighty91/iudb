from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("logistics", "0002_transfer_delivery_transfer_transferitem_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="order",
            name="is_recurring",
            field=models.BooleanField(default=False, verbose_name="Wiederkehrend"),
        ),
        migrations.AddField(
            model_name="order",
            name="interval_days",
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name="Intervall (Tage)"),
        ),
        migrations.AddField(
            model_name="order",
            name="next_run_at",
            field=models.DateTimeField(blank=True, db_index=True, null=True, verbose_name="Nächste Erstellung"),
        ),
    ]
