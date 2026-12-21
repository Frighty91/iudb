"""Second pass of 0004: also merge or rename placeholders with internal lower-case names that came
from text pages without a game id ("slayer" from "prototypen: slayer" on a research page). See
techtree/merge.py.
"""

from django.db import migrations


def forwards(apps, schema_editor):
    from techtree.merge import merge_provisional_duplicates

    merge_provisional_duplicates(apps.get_model("techtree", "TechItem"))


class Migration(migrations.Migration):
    dependencies = [("techtree", "0004_merge_provisional_duplicates")]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
