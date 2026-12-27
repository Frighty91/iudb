"""Game rounds (user, 2026-12-27): the game starts anew from time to time. Data of a round (planets, scans, players,
orders, owned marks, ...) is cleared for the new round; everything else (accounts, settings, the tech tree, pasted
texts) stays. Before every change the active round is saved completely as a RoundArchive, and any round can be made
active again from its latest archive, so one can switch back and forth without losing anything.

Which tables belong to a round is declared by each app in ``<app>/rounds.py`` (``ROUND_MODELS``, optional
``carry_over()``), so apps stay decoupled. Archives use Django's serializers and the ORM only, so SQLite, PostgreSQL
and MariaDB work alike; loading follows what ``loaddata`` does (constraint checks after loading, sequence reset).
"""

from __future__ import annotations

import base64
import importlib
import json
import zlib

from django.apps import apps
from django.core import serializers
from django.core.management.color import no_style
from django.db import connection, transaction

from .models import Round, RoundAccess, RoundArchive

# second confirmation on the admin page (user, 2026-12-27)
CONFIRM_CODE = "0815"


# Settings of the installation that belong to a round (user, 2026-12-27). Alliance and game: a new round takes them
# over; limits and deadlines: a new round starts with these defaults.
SITE_ROUND_COPIED = ("alliance_name", "alliance_tag", "game_url")
SITE_ROUND_DEFAULTS = {
    "parser_history_limit": 100,
    "max_reservations_per_user": 2,
    "reservation_days": 20,
    "max_scan_reservations_per_user": 15,
    "scan_reservation_days": 5,
    "max_offers_per_user": 5,
    "max_orders_per_user": 5,
    "allow_ingest_manual": False,
    "allow_ingest_clipboard": True,
    "allow_ingest_bookmarklet": True,
    "show_sitting": False,
}
SITE_ROUND_FIELDS = (*SITE_ROUND_COPIED, *SITE_ROUND_DEFAULTS)


def save_values() -> dict:
    from .models import SiteSettings

    site = SiteSettings.load()
    return {field: getattr(site, field) for field in SITE_ROUND_FIELDS}


def restore_values(data: dict) -> None:
    from .models import SiteSettings

    site = SiteSettings.load()
    SiteSettings.objects.filter(pk=site.pk).update(**{k: v for k, v in data.items() if k in SITE_ROUND_FIELDS})


def reset_values() -> None:
    from .models import SiteSettings

    site = SiteSettings.load()
    SiteSettings.objects.filter(pk=site.pk).update(**SITE_ROUND_DEFAULTS)


def _round_modules():
    """Modules ``<app>.rounds`` that declare round tables or round values (save/restore/reset_values)."""
    for config in apps.get_app_configs():
        try:
            module = importlib.import_module(f"{config.name}.rounds")
        except ModuleNotFoundError:
            continue
        if hasattr(module, "ROUND_MODELS") or hasattr(module, "save_values") or hasattr(module, "reset_values"):
            yield module


def round_models() -> list:
    """All round tables in the order the apps declare them (loading checks the links only at the end, deleting
    follows the cascades, so the order does not matter)."""
    return [apps.get_model(label) for module in _round_modules() for label in getattr(module, "ROUND_MODELS", ())]


def counts() -> dict[str, int]:
    """Entries per round table (German plural name -> count), for the preview."""
    return {str(model._meta.verbose_name_plural): model._base_manager.count() for model in round_models()}


def _pack(text: str) -> str:
    return base64.b64encode(zlib.compress(text.encode(), 6)).decode()


def _unpack(data: str) -> str:
    return zlib.decompress(base64.b64decode(data)).decode()


def save_archive(user=None, reason: str = "") -> RoundArchive:
    """Save all data of the active round."""
    models = round_models()
    objects = [obj for model in models for obj in model._base_manager.order_by("pk")]
    text = serializers.serialize("json", objects)
    values = {module.__name__: module.save_values() for module in _round_modules() if hasattr(module, "save_values")}
    return RoundArchive.objects.create(
        round=Round.active(),
        created_by=user,
        reason=reason[:200],
        counts=counts(),
        data=_pack(text),
        values=json.loads(json.dumps(values, default=str)),
    )


def _clear() -> None:
    """Delete the data of the active round (children first; cascades stay inside the round tables)."""
    for model in reversed(round_models()):
        model._base_manager.all().delete()


def _load(archive: RoundArchive) -> int:
    """Bring back the data of an archive. Rows that point to something that no longer exists outside the round
    (e.g. a tech tree entry removed since) cannot be restored: optional links are emptied, other rows are left out
    (they stay in the archive). Returns the number of rows left out."""
    round_set = set(round_models())
    objects = list(serializers.deserialize("json", _unpack(archive.data), ignorenonexistent=True))
    existing: dict = {}

    def exists(model, pk) -> bool:
        if model not in existing:
            existing[model] = set(model._base_manager.values_list("pk", flat=True))
        return pk in existing[model]

    skipped: set = set()
    changed = True
    while changed:
        changed = False
        kept_keys = {(type(o.object), o.object.pk) for o in objects if id(o) not in skipped}
        for o in objects:
            if id(o) in skipped:
                continue
            for field in o.object._meta.concrete_fields:
                if not field.is_relation or not field.many_to_one and not field.one_to_one:
                    continue
                value = getattr(o.object, field.attname)
                if value is None:
                    continue
                target = field.related_model
                ok = (target, value) in kept_keys if target in round_set else exists(target, value)
                if ok:
                    continue
                if field.null:
                    setattr(o.object, field.attname, None)
                else:
                    skipped.add(id(o))
                    changed = True
                    break
    loaded = [o for o in objects if id(o) not in skipped]
    with connection.constraint_checks_disabled():
        for o in loaded:
            o.save()
    models = list(round_set)
    connection.check_constraints(table_names=[model._meta.db_table for model in models])
    statements = connection.ops.sequence_reset_sql(no_style(), models)
    if statements:
        with connection.cursor() as cursor:
            for statement in statements:
                cursor.execute(statement)
    return len(skipped)


def start_new_round(name: str, user=None) -> tuple[Round, RoundArchive]:
    """Save the active round, clear its data and start the next round (the goal planner settings come along)."""
    with transaction.atomic():
        current = Round.active()
        archive = save_archive(user, f"vor dem Start einer neuen Runde ({name})")
        restores = [module.carry_over() for module in _round_modules() if hasattr(module, "carry_over")]
        _clear()
        number = (Round.objects.order_by("-number").values_list("number", flat=True).first() or 0) + 1
        Round.objects.filter(pk=current.pk).update(is_active=False)
        # members have to be let in for the new round (accounts stay; admins always get in)
        new = Round.objects.create(
            number=number, name=name[:100] or f"Runde {number}", is_active=True, approval_required=True
        )
        for restore in restores:
            restore()
        for module in _round_modules():
            if hasattr(module, "reset_values"):
                module.reset_values()
    return new, archive


def activate_round(target: Round, user=None) -> tuple[RoundArchive, int]:
    """Save the active round, clear its data and bring back the latest archive of ``target``. Returns the archive
    of the round that was active and the number of rows that could not be restored."""
    with transaction.atomic():
        current = Round.active()
        archive = save_archive(user, f"vor dem Wechsel zu Runde {target.number}")
        source = target.archives.order_by("-created_at", "-pk").first()
        _clear()
        Round.objects.filter(pk=current.pk).update(is_active=False)
        Round.objects.filter(pk=target.pk).update(is_active=True)
        skipped = _load(source) if source is not None else 0
        if source is not None:
            for module in _round_modules():
                # archives from before a setting belonged to the round have no values for it: left as they are
                if hasattr(module, "restore_values") and module.__name__ in (source.values or {}):
                    module.restore_values(source.values[module.__name__])
    return archive, skipped


def has_round_access(user) -> bool:
    """May the user use iudb in the active round? Admins always; otherwise if the round needs no approval or the
    member was let in."""
    if not user.is_authenticated or user.is_alliance_admin:
        return True
    current = Round.active()
    return not current.approval_required or RoundAccess.objects.filter(round=current, user=user).exists()


def grant_access(user, approved_by=None, round_=None) -> None:
    current = round_ or Round.active()
    RoundAccess.objects.get_or_create(round=current, user=user, defaults={"approved_by": approved_by})
