"""Values of a game round in the accounts app (see core/rounds.py). Accounts themselves stay across rounds; what
belongs to a round is saved with it and starts with defaults in a new round (user, 2026-12-27):

- the permissions of the roles (Rechteverwaltung): all off except for the admin role,
- who has which role: everyone except admins gets the guest role ("Gast", the first role) and has to be given a
  new one,
- the profile choices (Rang im Spiel, Spielstil, Staatsform with colours): the defaults in choices_config,
- the round values of each member's profile: rank, play style, assigned fleeter, government, home planet and
  visibility (automatic), colonisable gravity 0,5 to 2,0.
"""

PROFILE_FIELDS = (
    "game_rank",
    "game_rank_color",
    "play_style",
    "assigned_fleeter_id",
    "government",
    "home_planet",
    "home_planet_auto",
    "auto_home_planet",
    "gravity_min",
    "gravity_max",
    "visibility_range",
    "auto_visibility",
    "auto_visibility_range",
)
PROFILE_DEFAULTS = {
    "game_rank": "",
    "game_rank_color": "",
    "play_style": "",
    "assigned_fleeter_id": None,
    "government": "",
    "home_planet": "",
    "home_planet_auto": True,
    "auto_home_planet": "",
    "gravity_min": 0.5,
    "gravity_max": 2.0,
    "visibility_range": "",
    "auto_visibility": True,
    "auto_visibility_range": "",
}


def _role_flags():
    from .models import Role

    return [
        f.name for f in Role._meta.concrete_fields if f.get_internal_type() == "BooleanField" and f.name != "is_admin"
    ]


def save_values() -> dict:
    from .choices_config import load_profile_choices
    from .models import Role, User

    flags = _role_flags()
    return {
        "roles": {str(r.pk): {f: getattr(r, f) for f in flags} for r in Role.objects.all()},
        "memberships": {str(u.pk): list(u.roles.values_list("pk", flat=True)) for u in User.objects.all()},
        "choices": load_profile_choices(),
        "profiles": {str(u.pk): {f: getattr(u, f) for f in PROFILE_FIELDS} for u in User.objects.all()},
    }


def restore_values(data: dict) -> None:
    from .choices_config import save_profile_choices
    from .models import Role, User

    flags = set(_role_flags())
    for pk, values in (data.get("roles") or {}).items():
        Role.objects.filter(pk=pk).update(**{k: v for k, v in values.items() if k in flags})
    if data.get("choices"):
        save_profile_choices(None, data["choices"])
    known_roles = set(Role.objects.values_list("pk", flat=True))
    for pk, role_ids in (data.get("memberships") or {}).items():
        user = User.objects.filter(pk=pk).first()
        if user is not None:
            # admins stay admins, so nobody locks themselves out by switching rounds
            admin_ids = list(user.roles.filter(is_admin=True).values_list("pk", flat=True))
            user.roles.set({*[r for r in role_ids if r in known_roles], *admin_ids})
    existing = set(User.objects.values_list("pk", flat=True))
    for pk, values in (data.get("profiles") or {}).items():
        values = {k: v for k, v in values.items() if k in PROFILE_FIELDS}
        if values.get("assigned_fleeter_id") not in existing:
            values["assigned_fleeter_id"] = None
        User.objects.filter(pk=pk).update(**values)


def reset_values() -> None:
    from .choices_config import DEFAULT_GOVERNMENTS, DEFAULT_PLAYSTYLES, DEFAULT_RANKS, save_profile_choices
    from .models import Role, User

    Role.objects.filter(is_admin=False).update(**dict.fromkeys(_role_flags(), False))
    # everyone except admins becomes a guest and needs a new role
    guest = Role.objects.filter(is_admin=False).order_by("sort_order", "pk").first()
    for user in User.objects.exclude(roles__is_admin=True).exclude(is_superuser=True):
        user.roles.set([guest] if guest else [])
    save_profile_choices(
        None,
        {
            "ranks": [dict(x) for x in DEFAULT_RANKS],
            "playstyles": [dict(x) for x in DEFAULT_PLAYSTYLES],
            "governments": [dict(x) for x in DEFAULT_GOVERNMENTS],
        },
    )
    User.objects.update(**PROFILE_DEFAULTS)
