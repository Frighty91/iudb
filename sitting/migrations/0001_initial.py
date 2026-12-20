# Generated for Django 6.1 on 2026-12-20

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('techtree', '0003_ownedtech_count'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='SitterOrder',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('building', 'Gebäude'), ('ship', 'Schiffe'), ('research', 'Forschung'), ('other', 'Sonstiges')], default='other', max_length=10, verbose_name='Art')),
                ('quantity', models.PositiveIntegerField(blank=True, null=True, verbose_name='Anzahl')),
                ('planet', models.CharField(blank=True, help_text='Koordinaten, z. B. 3:42:3', max_length=20, verbose_name='Planet')),
                ('earliest', models.DateTimeField(blank=True, help_text='z. B. wenn die erste Bauschleife endet', null=True, verbose_name='frühestens')),
                ('due', models.DateTimeField(blank=True, help_text='z. B. wenn die Bauschleife leer ist', null=True, verbose_name='fällig ab')),
                ('task', models.TextField(blank=True, verbose_name='Auftrag')),
                ('is_standing', models.BooleanField(default=False, help_text='Gilt längere Zeit, z. B. bei Urlaub oder um Werften voll zu halten.', verbose_name='Dauerauftrag')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='Erstellt')),
                ('done_at', models.DateTimeField(blank=True, null=True, verbose_name='Erledigt')),
                ('created_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('done_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('item', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='techtree.techitem', verbose_name='Gebäude, Schiff oder Forschung')),
                ('owner', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='sitter_orders', to=settings.AUTH_USER_MODEL, verbose_name='Für')),
            ],
            options={
                'verbose_name': 'Sitterauftrag',
                'verbose_name_plural': 'Sitteraufträge',
                'ordering': ['due', 'pk'],
            },
        ),
        migrations.CreateModel(
            name='SitterEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('action', models.CharField(choices=[('done', 'Auftrag erledigt'), ('free', 'Ohne Auftrag geholfen'), ('note', 'Notiz')], max_length=10, verbose_name='Aktion')),
                ('text', models.CharField(blank=True, max_length=500, verbose_name='Notiz')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='Zeit')),
                ('owner', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='sat_events', to=settings.AUTH_USER_MODEL, verbose_name='Bei')),
                ('sitter', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='sitter_events', to=settings.AUTH_USER_MODEL, verbose_name='Sitter')),
                ('order', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='events', to='sitting.sitterorder', verbose_name='Auftrag')),
            ],
            options={
                'verbose_name': 'Sitter-Eintrag',
                'verbose_name_plural': 'Sitterhistorie',
                'ordering': ['-created_at', '-pk'],
            },
        ),
        migrations.CreateModel(
            name='SitterSettings',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('allow_sitting', models.BooleanField(default=True, help_text='Aus: Andere sehen deinen Sitter-Hinweis nur bei deinen eigenen Sitteraufträgen.', verbose_name='Andere dürfen mich sitten')),
                ('access_note', models.CharField(blank=True, help_text='Platzhalter, bis IceUniverse einen Sitter-Zugang anbietet: z. B. wie man dich erreicht oder wo der Zugang im Spiel steht. Keine Passwörter eintragen!', max_length=300, verbose_name='Sitter-Zugang')),
                ('rules_accepted_at', models.DateTimeField(blank=True, null=True, verbose_name='Sitterrichtlinien angenommen')),
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='sitter_settings', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Sitter-Einstellung',
                'verbose_name_plural': 'Sitter-Einstellungen',
            },
        ),
    ]
