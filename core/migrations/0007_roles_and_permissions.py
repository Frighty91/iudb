from django.db import migrations, models


def seed_roles_and_migrate_users(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    User = apps.get_model("accounts", "User")
    Invite = apps.get_model("accounts", "Invite")

    all_flags = {
        "can_ingest": True,
        "can_offers": True,
        "can_orders": True,
        "can_invite": True,
        "can_delete_parses": True,
        "can_view_admin_history": True,
        "can_view_admin_roles": True,
        "can_view_admin_settings": True,
        "can_view_admin_placeholder1": True,
        "can_view_admin_placeholder2": True,
        "can_edit_member_name": True,
        "can_edit_member_role": True,
        "can_edit_member_rank": True,
        "can_edit_member_active": True,
        "can_edit_member_homeplanet": True,
        "can_see_economy": True,
    }

    admin_role, _ = Role.objects.get_or_create(
        is_admin=True,
        defaults={"name": "Admin", "sort_order": 0, **all_flags},
    )
    member_role, _ = Role.objects.get_or_create(
        sort_order=1,
        is_admin=False,
        defaults={
            "name": "Mitglied",
            "can_ingest": True,
            "can_offers": True,
            "can_orders": True,
            "can_see_economy": True,
        },
    )
    guest_role, _ = Role.objects.get_or_create(
        sort_order=2,
        is_admin=False,
        defaults={"name": "Gast", "can_see_economy": False},
    )
    for idx in (3, 4, 5):
        Role.objects.get_or_create(
            sort_order=idx,
            is_admin=False,
            defaults={"name": f"Rolle {idx}"},
        )

    for user in User.objects.all():
        old_role = getattr(user, "role", "")
        if user.is_superuser or old_role == "admin":
            user.roles.add(admin_role)
        elif old_role == "guest":
            user.roles.add(guest_role)
        else:
            user.roles.add(member_role)

        if user.game_rank == "member":
            user.game_rank = ""
            user.save(update_fields=["game_rank"])
        elif user.game_rank in ("hp", "hc"):
            user.game_rank = user.game_rank.upper()
            user.save(update_fields=["game_rank"])

    for invite in Invite.objects.all():
        old_role = getattr(invite, "role", "")
        if old_role == "admin":
            invite.roles.add(admin_role)
        elif old_role == "guest":
            invite.roles.add(guest_role)
        else:
            invite.roles.add(member_role)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0006_user_visibility_text"),
    ]

    operations = [
        migrations.CreateModel(
            name="Role",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=50, verbose_name="Rollenname")),
                ("is_admin", models.BooleanField(default=False, editable=False)),
                ("sort_order", models.PositiveSmallIntegerField(default=0)),
                ("can_ingest", models.BooleanField(default=False, verbose_name="Zugriff auf „Einfügen“")),
                ("can_offers", models.BooleanField(default=False, verbose_name="Zugriff auf Angebote")),
                ("can_orders", models.BooleanField(default=False, verbose_name="Zugriff auf Bestellungen")),
                ("can_invite", models.BooleanField(default=False, verbose_name="Mitglieder einladen")),
                ("can_delete_parses", models.BooleanField(default=False, verbose_name="Löschen von Parsereinträgen")),
                ("can_view_admin_history", models.BooleanField(default=False, verbose_name="Admin: Parserhistorie")),
                ("can_view_admin_roles", models.BooleanField(default=False, verbose_name="Admin: Rechteverwaltung")),
                (
                    "can_view_admin_settings",
                    models.BooleanField(default=False, verbose_name="Admin: Grundeinstellungen DB"),
                ),
                (
                    "can_view_admin_placeholder1",
                    models.BooleanField(default=False, verbose_name="Admin: Platzhalter 1"),
                ),
                (
                    "can_view_admin_placeholder2",
                    models.BooleanField(default=False, verbose_name="Admin: Platzhalter 2"),
                ),
                ("can_edit_member_name", models.BooleanField(default=False, verbose_name="Mitglied bearbeiten: Name")),
                ("can_edit_member_role", models.BooleanField(default=False, verbose_name="Mitglied bearbeiten: Rolle")),
                (
                    "can_edit_member_rank",
                    models.BooleanField(default=False, verbose_name="Mitglied bearbeiten: Rang im Spiel"),
                ),

                (
                    "can_edit_member_active",
                    models.BooleanField(default=False, verbose_name="Mitglied bearbeiten: Konto aktiv"),
                ),
                (
                    "can_edit_member_homeplanet",
                    models.BooleanField(default=False, verbose_name="Mitglied bearbeiten: Heimatplanet"),
                ),
                (
                    "can_see_economy",
                    models.BooleanField(default=True, verbose_name="Darf Wirtschaft/Produktion sehen"),
                ),
            ],
            options={
                "verbose_name": "Rolle",
                "verbose_name_plural": "Rollen",
                "ordering": ["sort_order", "id"],
            },
        ),
        migrations.AddField(
            model_name="user",
            name="roles",
            field=models.ManyToManyField(blank=True, related_name="users", to="accounts.role", verbose_name="Rollen"),
        ),
        migrations.AddField(
            model_name="invite",
            name="roles",
            field=models.ManyToManyField(blank=True, to="accounts.role", verbose_name="Rollen"),
        ),
        migrations.AlterField(
            model_name="user",
            name="game_rank",
            field=models.CharField(
                blank=True,
                help_text="Nur Info für den Stand in der Allianz (HP, HC oder Freitext, max. 8 Zeichen).",
                max_length=8,
                verbose_name="Rang im Spiel",
            ),
        ),
        migrations.RunPython(seed_roles_and_migrate_users, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name="user",
            name="role",
        ),
        migrations.RemoveField(
            model_name="invite",
            name="role",
        ),
    ]
