"""The sidebar parser read "🔷 VV4A 0" in the bunker as resource "A" (a name with a digit).

That created a resource "A" (key "a") and an entry "a" in every stored planet status. Move the
bunker value to VV4A where VV4A has none and drop the "a" entries; delete the resource "A" if
nothing refers to it any more.
"""

from django.db import migrations


def forwards(apps, schema_editor):
    PlanetStatus = apps.get_model("economy", "PlanetStatus")
    Resource = apps.get_model("techtree", "Resource")
    for status in PlanetStatus.objects.all().iterator():
        resources = status.resources or {}
        wrong = resources.pop("a", None)
        if wrong is None:
            continue
        if "bunker" in wrong:
            vv4a = resources.setdefault("vv4a", {"name": "VV4A", "order": 30})
            vv4a.setdefault("bunker", wrong["bunker"])
        status.resources = resources
        status.save(update_fields=["resources"])
    for resource in Resource.objects.filter(key="a", name="A"):
        used = any(
            relation.related_model._default_manager.filter(**{relation.field.name: resource}).exists()
            for relation in Resource._meta.related_objects
            if relation.one_to_many or relation.one_to_one
        )
        if not used:
            resource.delete()


class Migration(migrations.Migration):
    dependencies = [
        ("economy", "0001_initial"),
        ("techtree", "0005_merge_internal_ship_names"),
        # their foreign keys to Resource must be known to the historical models
        ("logistics", "0004_offer_models"),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
