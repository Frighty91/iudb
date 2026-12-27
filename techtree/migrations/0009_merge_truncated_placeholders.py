"""Merge placeholders with a cut-off name ("Fängt mal wer den Müll wieder ein? Er rennt") into the known item with
the full name. See techtree/merge.py.
"""

from django.db import migrations


def forwards(apps, schema_editor):
    from techtree.merge import merge_truncated_placeholders

    merge_truncated_placeholders(apps.get_model("techtree", "TechItem"))


class Migration(migrations.Migration):
    dependencies = [("techtree", "0008_plannerresult")]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
