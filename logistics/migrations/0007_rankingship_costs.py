from django.db import migrations, models


def credits_to_costs(apps, schema_editor):
    RankingShip = apps.get_model("logistics", "RankingShip")
    for setting in RankingShip.objects.exclude(credits__isnull=True):
        setting.costs = {"credits": setting.credits}
        setting.save(update_fields=["costs"])


def costs_to_credits(apps, schema_editor):
    RankingShip = apps.get_model("logistics", "RankingShip")
    for setting in RankingShip.objects.all():
        credits = (setting.costs or {}).get("credits")
        if credits is not None:
            setting.credits = credits
            setting.save(update_fields=["credits"])


class Migration(migrations.Migration):
    dependencies = [
        ("logistics", "0006_transfership_rankingship"),
    ]

    operations = [
        migrations.AddField(
            model_name="rankingship",
            name="costs",
            field=models.JSONField(
                blank=True,
                default=dict,
                help_text="Eigene Kosten je Ressource; fehlende Ressourcen: Kosten aus dem Techtree.",
                verbose_name="Kosten",
            ),
        ),
        migrations.RunPython(credits_to_costs, costs_to_credits),
        migrations.RemoveField(model_name="rankingship", name="credits"),
    ]
