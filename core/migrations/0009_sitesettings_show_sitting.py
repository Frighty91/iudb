# Generated for Django 6.1 on 2026-12-20

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0008_sitesettings_scan_reservations'),
    ]

    operations = [
        migrations.AddField(
            model_name='sitesettings',
            name='show_sitting',
            field=models.BooleanField(default=False, help_text='Vorbereitung: IceUniverse hat noch kein Sitten. Ausgeblendet sehen nur Admins die Seite.', verbose_name='Seite „Sitten“ anzeigen'),
        ),
    ]
