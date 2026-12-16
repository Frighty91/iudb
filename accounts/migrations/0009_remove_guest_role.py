from django.db import migrations

def remove_guest_role(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    Role.objects.filter(is_admin=False, sort_order=1).delete()

class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0008_playstyle_perm_and_rank_color"),
    ]

    operations = [
        migrations.RunPython(remove_guest_role, migrations.RunPython.noop),
    ]
