from django.db import migrations


def restore_five_roles(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")

    # Falls Gast (sort_order=1) gelöscht wurde, wieder anlegen
    Role.objects.get_or_create(
        is_admin=False,
        sort_order=1,
        defaults={"name": "Gast", "can_see_economy": False},
    )

    # Sicherstellen, dass genau 5 nicht-Admin-Rollen mit sort_order 1..5 existieren
    desired_order = ["Gast", "Padawan", "Obi Wan", "Debugger", "Jedi"]
    existing_by_name = {r.name: r for r in Role.objects.filter(is_admin=False)}

    for idx, title in enumerate(desired_order, start=1):
        role = existing_by_name.get(title)
        if role is None:
            role, _ = Role.objects.get_or_create(
                is_admin=False,
                sort_order=idx,
                defaults={"name": title},
            )
        elif role.sort_order != idx:
            role.sort_order = idx
            role.save(update_fields=["sort_order"])


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0009_remove_guest_role"),
    ]

    operations = [
        migrations.RunPython(restore_five_roles, migrations.RunPython.noop),
    ]
