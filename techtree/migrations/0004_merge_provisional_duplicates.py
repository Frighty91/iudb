"""Merge tech items that exist twice: a placeholder named after the game id ("systrans", from the
game API) and the item with its display name ("Systrans (Systemtransporter Klasse 1)").

References (orders, offers, sitter orders, requirements, owned marks, costs, revisions) move to
the item with the display name; nothing else is deleted. See techtree/merge.py.
"""

from django.db import migrations


def forwards(apps, schema_editor):
    from techtree.merge import merge_provisional_duplicates

    merge_provisional_duplicates(apps.get_model("techtree", "TechItem"))


class Migration(migrations.Migration):
    dependencies = [
        ("techtree", "0003_ownedtech_count"),
        # their foreign keys to TechItem must be known to the historical models
        ("logistics", "0004_offer_models"),
        ("sitting", "0001_initial"),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
