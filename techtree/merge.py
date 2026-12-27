"""Merge duplicate tech items.

The game API names some items only by game id ("systrans"); iudb then creates a placeholder with
a provisional name made from the id. A pasted page knows the display name, often with a type in
brackets ("Systrans (Systemtransporter Klasse 1)"). Both mean the same item and are merged.

The functions work on the model class they are given, so the data migration can pass its
historical models. They find every relation to TechItem through ``_meta.related_objects``, so
orders, offers and sitter orders are moved without importing those apps.
"""

from __future__ import annotations

import logging
import re

from django.db import transaction
from django.db.models import Q

from .models import make_slug

logger = logging.getLogger(__name__)


def base_name(name: str) -> str:
    """Display name without a trailing type in brackets: "Crux (Systemtransporter Kolonisten)" -> "Crux"."""
    name = (name or "").strip()
    if name.endswith(")") and " (" in name:
        return name[: name.index(" (")].strip()
    return name


def is_provisional(item) -> bool:
    """Item still known only by an internal name instead of its display name.

    Either the name was made from the game id (API), or it is a placeholder with an internal
    lower-case name without type: research pages of prototypes name their ship as
    "prototypen: slayer" (text page, no game id), while the display name is "Slayer (Zerstörer)".
    """
    if item.game_id and item.name == item.game_id.replace("_", " "):
        return True
    if not item.is_placeholder:
        return False
    return bool(item.game_id) or (item.name == item.name.lower() and "(" not in item.name)


def _key(name: str) -> str:
    return make_slug(name or "")


def _keys(name: str) -> set[str]:
    """Full name and name without the type in brackets, as slugs."""
    return {_key(name), _key(base_name(name))}


def named_match(tech_item_model, provisional_name: str, kind: str | None, exclude_pk=None):
    """The one item of this kind with a display name for a provisional name ("systrans" ->
    "Systrans (Systemtransporter Klasse 1)", "lurch systemtransporter klasse 2" -> "Lurch
    (Systemtransporter Klasse 2)"). None if there is no or more than one candidate."""
    key = _key(provisional_name)
    if not key:
        return None
    candidates = tech_item_model.objects.all()
    if kind:
        candidates = candidates.filter(kind=kind)
    if exclude_pk is not None:
        candidates = candidates.exclude(pk=exclude_pk)
    found = [item for item in candidates if not is_provisional(item) and key in _keys(item.name)]
    return found[0] if len(found) == 1 else None


def display_name(tech_item_model, provisional_name: str, exclude_pk=None) -> str | None:
    """A display name for a provisional name from any item, e.g. the prototype research
    "Systrans (Systemtransporter Klasse 1)" of the research overview for the ship "systrans".
    Only if exactly one name fits and it differs from the provisional name."""
    key = _key(provisional_name)
    if not key:
        return None
    items = tech_item_model.objects.all()
    if exclude_pk is not None:
        items = items.exclude(pk=exclude_pk)
    names = {item.name for item in items if not is_provisional(item) and key in _keys(item.name)}
    if len(names) != 1:
        return None
    name = names.pop()
    return name if name != provisional_name else None


def provisional_match(tech_item_model, display_name: str, kind: str | None, exclude_pk=None):
    """The one provisional item for a display name ("Systrans (…)" -> "systrans")."""
    keys = _keys(display_name)
    candidates = tech_item_model.objects.all()
    if kind:
        candidates = candidates.filter(kind=kind)
    if exclude_pk is not None:
        candidates = candidates.exclude(pk=exclude_pk)
    found = [item for item in candidates if is_provisional(item) and _key(item.name) in keys]
    return found[0] if len(found) == 1 else None


def rename_to_display_name(item, name: str) -> None:
    """Give a provisional item its display name (and a slug made from it)."""
    model = type(item)
    slugs = [_key(name), f"{_key(name)[:110]}-{item.kind}"]
    slug = next((s for s in slugs if not model.objects.filter(slug=s).exclude(pk=item.pk).exists()), None)
    number = 2
    while slug is None:
        candidate = f"{slugs[-1][:110]}-{number}"
        if not model.objects.filter(slug=candidate).exclude(pk=item.pk).exists():
            slug = candidate
        number += 1
    item.name = name[:150]
    item.slug = slug
    item.save(update_fields=["name", "slug"])


def merge_items(source, target) -> None:
    """Move everything that refers to ``source`` to ``target`` and delete ``source``.

    Unique rows (requirements, owned marks, costs) that ``target`` already has are dropped.
    """
    model = type(source)
    if source.pk == target.pk:
        return
    if source.game_id and not target.game_id:
        target.game_id = source.game_id
        target.save(update_fields=["game_id"])
    done_requirements = False
    for relation in model._meta.related_objects:
        if not (relation.one_to_many or relation.one_to_one):
            continue
        related = relation.related_model
        field = relation.field.name
        label = related._meta.label_lower
        rows = related._default_manager.filter(**{field: source})
        if label == "techtree.requirement":
            if not done_requirements:
                _merge_requirements(related, source, target)
                done_requirements = True
        elif label == "techtree.ownedtech":
            for mark in rows:
                if related._default_manager.filter(user_id=mark.user_id, item=target).exists():
                    mark.delete()
                else:
                    related._default_manager.filter(pk=mark.pk).update(item=target)
        elif label == "techtree.cost":
            for cost in rows:
                if related._default_manager.filter(item=target, resource_id=cost.resource_id).exists():
                    cost.delete()
                else:
                    related._default_manager.filter(pk=cost.pk).update(item=target)
        elif relation.one_to_one and related._default_manager.filter(**{field: target}).exists():
            rows.delete()  # e.g. ranking settings of a ship: the target keeps its own
        else:
            rows.update(**{field: target})
    source.delete()


def _merge_requirements(requirement_model, source, target) -> None:
    manager = requirement_model._default_manager
    for statement in manager.filter(Q(item=source) | Q(requires=source) | Q(origin=source)):
        ends = {
            name: target.pk if getattr(statement, f"{name}_id") == source.pk else getattr(statement, f"{name}_id")
            for name in ("item", "requires", "origin")
        }
        duplicate = manager.filter(item_id=ends["item"], requires_id=ends["requires"], origin_id=ends["origin"])
        if ends["item"] == ends["requires"] or duplicate.exclude(pk=statement.pk).exists():
            statement.delete()
        else:
            manager.filter(pk=statement.pk).update(
                item_id=ends["item"], requires_id=ends["requires"], origin_id=ends["origin"]
            )


def merge_provisional_duplicates(tech_item_model) -> tuple[int, int]:
    """Merge every provisional item into the one item of its kind with its display name, or give
    it the display name another item (e.g. a prototype research) knows. Returns (merged, renamed)."""
    merged = renamed = 0
    for item in list(tech_item_model.objects.all()):
        if not is_provisional(item) or not tech_item_model.objects.filter(pk=item.pk).exists():
            continue
        try:
            with transaction.atomic():  # one item at a time; a failure only skips this item
                target = named_match(tech_item_model, item.name, item.kind, exclude_pk=item.pk)
                if target is not None:
                    merge_items(item, target)
                    merged += 1
                    continue
                name = display_name(tech_item_model, item.name, exclude_pk=item.pk)
                if name:
                    rename_to_display_name(item, name)
                    renamed += 1
        except Exception:  # noqa: BLE001 - keep the deployment running, log and skip
            logger.exception("Could not merge or rename tech item %s (%s)", item.pk, item.name)
    return merged, renamed


# Placeholders with a cut-off name (user, 2026-12-27: "Fängt mal wer den Müll wieder ein? Er rennt" next to the item
# "Fängt mal wer den Müll wieder ein? Er rennt schon wieder weg!"): a page named the item with a shortened name.
TRUNCATED_MIN = 15


def _plain(name: str) -> str:
    return " ".join((name or "").casefold().split()).rstrip(" .…,;:-")


def _words(name: str) -> list[str]:
    return re.sub(r"[^\w\s]", " ", (name or "").casefold()).split()


def _one_edit(a: str, b: str) -> bool:
    """Equal except for one inserted, deleted or changed letter ("rent" / "rennt")."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) <= 1
    if len(a) > len(b):
        a, b = b, a
    return any(b[:i] + b[i + 1 :] == a for i in range(len(b)))


def _similarity(short: str, full: str) -> float:
    """1.0 if a written name stands for a full name: its beginning, word by word (the last word may be cut off),
    allowing punctuation and case differences and one changed letter in at most two longer words; numbers, roman
    numerals and short words must be equal ("Klasse 1" is not "Klasse 2"). 0.0 otherwise."""
    ws, wf = _words(short), _words(full)
    if not ws or len(ws) > len(wf):
        return 0.0
    changed = 0
    for index, (a, b) in enumerate(zip(ws, wf, strict=False)):
        if a == b or (index == len(ws) - 1 and len(a) >= 3 and b.startswith(a)):
            continue
        if len(a) >= 4 and len(b) >= 4 and not a.isdigit() and _one_edit(a, b):
            changed += 1
            continue
        return 0.0
    return 1.0 if changed <= 2 else 0.0


SIMILAR_MIN = 1.0


def full_name_match(tech_item_model, short_name: str, kind: str | None, exclude_pk=None):
    """The one known item (with its own page) a cut-off or slightly differently written name stands for (at least
    15 characters), preferring the same kind. None if no item fits well or two fit about equally."""
    short = _plain(short_name)
    if len(short) < TRUNCATED_MIN:
        return None
    known = tech_item_model.objects.filter(is_placeholder=False)
    if exclude_pk is not None:
        known = known.exclude(pk=exclude_pk)
    scored = []
    for item in known:
        full = _plain(item.name)
        if full == short:
            continue
        score = _similarity(short, full)
        if score >= SIMILAR_MIN:
            scored.append((score + (0.01 if kind and item.kind == kind else 0), item))
    if not scored:
        return None
    scored.sort(key=lambda pair: -pair[0])
    if len(scored) > 1 and scored[1][0] >= scored[0][0]:
        return None
    return scored[0][1]


def _used_outside_techtree(item) -> bool:
    """Orders, offers, sitter orders or ship settings refer to the item (those must not be lost)."""
    for relation in type(item)._meta.related_objects:
        if not (relation.one_to_many or relation.one_to_one):
            continue
        related = relation.related_model
        if related._meta.app_label == "techtree":
            continue
        if related._default_manager.filter(**{relation.field.name: item}).exists():
            return True
    return False


def drop_similar_placeholders(tech_item_model, only_for=None) -> int:
    """Discard placeholders ("Infoseite fehlt") with a cut-off or slightly different name of a known item, with what
    only they had (user, 2026-12-27: old entries from the template project are dropped, not merged); only for
    ``only_for`` if given. A placeholder used by orders or offers is merged instead, so nothing of that is lost.
    Returns the number of placeholders removed."""
    removed = 0
    placeholders = list(tech_item_model.objects.filter(is_placeholder=True))
    if only_for is not None:
        full = _plain(only_for.name)
        placeholders = [
            p
            for p in placeholders
            if len(_plain(p.name)) >= TRUNCATED_MIN and _similarity(_plain(p.name), full) >= SIMILAR_MIN
        ]
    for item in placeholders:
        try:
            with transaction.atomic():
                target = full_name_match(tech_item_model, item.name, item.kind, exclude_pk=item.pk)
                if target is None or (only_for is not None and target.pk != only_for.pk):
                    continue
                if _used_outside_techtree(item):
                    merge_items(item, target)
                else:
                    item.delete()
                removed += 1
        except Exception:  # noqa: BLE001 - keep the deployment running, log and skip
            logger.exception("Could not drop tech item %s (%s)", item.pk, item.name)
    return removed
