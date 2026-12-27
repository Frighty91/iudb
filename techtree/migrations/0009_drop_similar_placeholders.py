"""Drop placeholders with a cut-off or slightly different name of a known item ("Fängt mal wer den Müll wieder ein?
Er rennt", old entries of the template project). See techtree/merge.py.
"""

from django.db import migrations


def forwards(apps, schema_editor):
    from techtree.merge import drop_similar_placeholders

    drop_similar_placeholders(apps.get_model("techtree", "TechItem"))


class Migration(migrations.Migration):
    dependencies = [("techtree", "0008_plannerresult")]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
