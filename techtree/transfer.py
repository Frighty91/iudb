"""Export and import of the shared tech tree as JSON (user, 2026-12-30).

Use case: before the parser entries of a round are deleted, an admin exports the tech tree and
imports it again later (or into another iudb). Only the shared data is written: items, costs and
requirements. What members own (``OwnedTech``), revisions and pastes stay out.
"""

from django.db import transaction
from django.utils import timezone

from .models import Cost, Requirement, Resource, TechItem

FORMAT = "iudb-techtree"
VERSION = 1
ITEM_FIELDS = ("name", "game_id", "kind", "category", "description", "fp", "duration", "effects", "attributes")


class ImportError_(ValueError):
    """The file is not a tech tree export iudb can read. The message is German and shown to the user."""


def export_tree() -> dict:
    items = TechItem.objects.order_by("kind", "category", "name").prefetch_related(
        "costs__resource", "requirements__requires", "requirements__origin"
    )
    return {
        "format": FORMAT,
        "version": VERSION,
        "exported_at": timezone.now().isoformat(),
        "resources": [{"key": r.key, "name": r.name, "order": r.order} for r in Resource.objects.all()],
        "items": [
            {
                "slug": item.slug,
                **{field: getattr(item, field) for field in ITEM_FIELDS},
                "placeholder": item.is_placeholder,
                "costs": {cost.resource.key: cost.amount for cost in item.costs.all()},
                "requires": [
                    {"slug": req.requires.slug, "min_level": req.min_level, "origin": req.origin.slug}
                    for req in item.requirements.all()
                ],
            }
            for item in items
        ],
    }


def _check(data) -> list[dict]:
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ImportError_("Das ist keine Techtree-Sicherung aus iudb.")
    if not isinstance(data.get("version"), int) or data["version"] > VERSION:
        raise ImportError_("Diese Sicherung stammt aus einer neueren iudb-Version und kann hier nicht gelesen werden.")
    items = data.get("items")
    if not isinstance(items, list):
        raise ImportError_("Die Sicherung enthält keine Einträge.")
    kinds = set(TechItem.Kind.values)
    for number, entry in enumerate(items, start=1):
        if not isinstance(entry, dict) or not entry.get("slug") or not entry.get("name"):
            raise ImportError_(f"Eintrag {number} hat keinen Namen oder Kurznamen.")
        if entry.get("kind") not in kinds:
            raise ImportError_(f"Eintrag {number} ({entry['name']}) hat eine unbekannte Art.")
    return items


@transaction.atomic
def import_tree(data, *, overwrite: bool = False) -> dict:
    """Create the items the database lacks; with ``overwrite`` also replace existing ones.

    Existing items are matched by slug, then by game id. Without ``overwrite`` an existing item is
    only filled in when it is a placeholder. Returns counts for the result message.
    """
    entries = _check(data)
    for res in data.get("resources") or []:
        if isinstance(res, dict) and res.get("key"):
            Resource.objects.get_or_create(
                key=str(res["key"])[:50],
                defaults={"name": str(res.get("name") or res["key"])[:50], "order": int(res.get("order") or 100)},
            )
    resources = {r.key: r for r in Resource.objects.all()}
    by_slug = {item.slug: item for item in TechItem.objects.all()}
    by_game_id = {item.game_id: item for item in by_slug.values() if item.game_id}

    stats = {"created": 0, "updated": 0, "kept": 0}
    written = {}  # slug in the file -> item whose costs and requirements come from the file
    items = {}  # slug in the file -> item in the database
    for entry in entries:
        item = by_slug.get(entry["slug"]) or (by_game_id.get(entry.get("game_id")) if entry.get("game_id") else None)
        values = {field: entry.get(field) for field in ITEM_FIELDS if field in entry}
        values["name"] = str(values["name"])[:150]
        for field, default in (("game_id", ""), ("category", ""), ("description", ""), ("duration", "")):
            values[field] = values.get(field) or default
        values["effects"] = values.get("effects") or []
        values["attributes"] = values.get("attributes") or {}
        values["is_placeholder"] = bool(entry.get("placeholder"))
        if item is None:
            if values["game_id"] and values["game_id"] in by_game_id:
                values["game_id"] = ""  # unique; the database already uses it
            item = TechItem.objects.create(slug=entry["slug"][:120], **values)
            by_slug[item.slug] = item
            if item.game_id:
                by_game_id[item.game_id] = item
            stats["created"] += 1
            written[entry["slug"]] = item
        elif overwrite or (item.is_placeholder and not values["is_placeholder"]):
            if values["game_id"] and by_game_id.get(values["game_id"], item) != item:
                values["game_id"] = item.game_id
            for field, value in values.items():
                setattr(item, field, value)
            item.save()
            stats["updated"] += 1
            written[entry["slug"]] = item
        else:
            stats["kept"] += 1
        items[entry["slug"]] = item

    for entry in entries:
        item = written.get(entry["slug"])
        if item is None:
            continue
        item.costs.all().delete()
        for key, amount in (entry.get("costs") or {}).items():
            resource = resources.get(key) or Resource.for_name(key)
            resources[resource.key] = resource
            Cost.objects.create(item=item, resource=resource, amount=int(amount))
        item.requirements.all().delete()
        for req in entry.get("requires") or []:
            requires = items.get(req.get("slug")) or by_slug.get(req.get("slug"))
            if requires is None or requires == item:
                continue
            origin = items.get(req.get("origin")) or by_slug.get(req.get("origin")) or item
            Requirement.objects.get_or_create(
                item=item, requires=requires, origin=origin, defaults={"min_level": req.get("min_level")}
            )
    return stats
