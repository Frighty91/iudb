from django.utils import timezone

from ingest.handlers import Outcome, handles

from .merge import base_name, drop_similar_placeholders, merge_items, provisional_match
from .models import Cost, OwnedTech, Requirement, Resource, TechItem, TechItemRevision


def _fix_base_costs(item, level_costs: dict) -> None:
    """Base costs equal to those of a later level came from a paste that misread the level (user, 2026-12-28:
    "Stufe: 0 / 8 · Nächste: 2" stored the costs of level 2 as those of the Kolonisationszentrum): replace them by
    the known costs of level 1, or drop them until a page of level 0 brings them."""
    base = {c.resource_id: c.amount for c in item.costs.all()}
    if not base:
        return
    for level, entry in level_costs.items():
        if level == "1":
            continue
        later = {Resource.for_name(name).pk: amount for name, amount in (entry.get("costs") or {}).items()}
        if later != base:
            continue
        item.costs.all().delete()
        first = (item.attributes.get("level_costs") or {}).get("1")
        if first and first.get("costs") != entry.get("costs"):
            for raw_name, amount in first["costs"].items():
                Cost.objects.update_or_create(
                    item=item, resource=Resource.for_name(raw_name), defaults={"amount": amount}
                )
        return


def _sync_owned(user, item, owned: bool | None, paste, count: int | None = None) -> None:
    """Sync the "owned" mark (and building count) of the submitting member.

    A mark is only removed if the text is newer than the mark, and a count only replaced by a
    newer one, so ``reparse`` of an old text does not undo newer progress.
    """
    if user is None or owned is None:
        return
    mark = OwnedTech.objects.filter(user=user, item=item).first()
    if owned and mark is None:
        mark = OwnedTech.objects.create(user=user, item=item)
    elif not owned and mark is not None and mark.updated_at < paste.submitted_at:
        mark.delete()
        return
    if mark is None or count is None:
        return
    if mark.counted_at is None or mark.counted_at <= paste.submitted_at:
        if (mark.count, mark.counted_at) != (count, paste.submitted_at):
            mark.count, mark.counted_at = count, paste.submitted_at
            mark.save(update_fields=["count", "counted_at", "updated_at"])


def _delete_orphan_placeholders(ids: set[int]) -> None:
    """Delete placeholders nothing refers to any more.

    Placeholders only exist because a page named them; when a corrected parse no longer
    names them (e.g. "Forschung abgeschlossen" misread as an unlock), they would linger.
    """
    for candidate in TechItem.objects.filter(pk__in=ids, is_placeholder=True):
        if (
            Requirement.objects.filter(item=candidate).exists()
            or Requirement.objects.filter(requires=candidate).exists()
            or OwnedTech.objects.filter(item=candidate).exists()
            or candidate.costs.exists()
        ):
            continue
        candidate.delete()


def _replace_statements(item: TechItem, data: dict) -> None:
    """Replace this page's statements (requirements and unlocks).

    The building list contains no requirements: then the known ones are kept.
    """
    dropped: set[int] = set()
    if data.get("requires_known", True):
        statements = Requirement.objects.filter(origin=item)
        for item_id, requires_id in statements.values_list("item_id", "requires_id"):
            dropped.update((item_id, requires_id))
        statements.delete()
    for entry in data.get("requires", []):
        required = TechItem.get_or_placeholder(entry["name"], entry.get("kind"), entry.get("game_id", ""))
        if required.pk != item.pk:
            Requirement.objects.get_or_create(
                item=item, requires=required, origin=item, defaults={"min_level": entry.get("level")}
            )
    for entry in data.get("enables", []):
        enabled = TechItem.get_or_placeholder(entry["name"], entry.get("kind"), entry.get("game_id", ""))
        if enabled.pk != item.pk:
            Requirement.objects.get_or_create(item=enabled, requires=item, origin=item)
    _delete_orphan_placeholders(dropped - {item.pk})


def _snapshot(item: TechItem) -> dict:
    return {
        "kind": item.kind,
        "category": item.category,
        "fp": item.fp,
        "duration": item.duration,
        "costs": {c.resource.name: c.amount for c in item.costs.select_related("resource")},
        "requires": sorted(
            f"{r.requires.name}{f' ({r.min_level})' if r.min_level else ''}"
            for r in item.requirements.filter(origin=item).select_related("requires")
        ),
        "enables": sorted(r.item.name for r in Requirement.objects.filter(origin=item, requires=item)),
        # scalar values only; the level table would clutter the history
        **{
            f"attr_{key}": value
            for key, value in sorted(item.attributes.items())
            if not isinstance(value, (list, dict)) and key != "api_import"
        },
    }


def _merge_placeholder(source: TechItem, target: TechItem) -> None:
    """Move everything that refers to the placeholder ``source`` to ``target`` and delete it."""
    merge_items(source, target)


def _locate(name: str, kind: str | None, game_id: str) -> TechItem | None:
    """Find the stored item for a page.

    An API import may first create a placeholder named after the game id (only the id was
    known) while a pasted page already created the item under its display name. Once the
    display name is known, the placeholder is merged into the named item.
    The same holds for a placeholder named after the game id ("systrans") and a page whose name
    adds a type in brackets ("Systrans (Systemtransporter Klasse 1)").
    """
    item = TechItem.find(name, kind, game_id)
    if game_id and item is not None and item.game_id == game_id and item.is_placeholder:
        named = TechItem.find(name, kind)
        if named is not None and named.pk != item.pk and not named.game_id:
            _merge_placeholder(item, named)
            return named
    if base_name(name) != name:
        # "Systrans (Systemtransporter Klasse 1)": a placeholder "systrans" from the API is the same item
        provisional = provisional_match(TechItem, name, kind, exclude_pk=item.pk if item else None)
        if provisional is not None:
            if item is None:
                return provisional  # adopted; save_tech_item gives it the display name and slug
            _merge_placeholder(provisional, item)
    return item


@handles("tech_item")
def save_tech_item(record, paste):
    data = record.data
    name = data["name"].strip()
    kind = data.get("kind") or None
    game_id = data.get("game_id", "")
    item = _locate(name, kind, game_id)
    created = item is None
    if created:
        item = TechItem(name=name[:150], slug=TechItem.free_slug(name, kind))
    before = {} if created or item.is_placeholder else _snapshot(item)

    if item.is_placeholder and not created and item.slug not in TechItem.slug_candidates(name, kind):
        # placeholder named after the game id or an internal name ("universitaet")
        item.slug = TechItem.free_slug(name, kind)
    if game_id:
        item.game_id = game_id
    item.name = name[:150]  # display name replaces e.g. the internal placeholder name "universitaet"
    item.kind = data.get("kind") or item.kind
    item.category = data.get("category") or item.category
    item.description = data.get("description") or item.description
    item.fp = data.get("fp") if data.get("fp") is not None else item.fp
    # Observed costs (building list) never overwrite costs that are already known.
    tentative = bool(data.get("costs_tentative"))
    skip_costs = tentative and not created and item.costs.exists()
    if not skip_costs:
        item.duration = data.get("duration") or item.duration
    item.effects = data.get("effects") or item.effects
    item.attributes = {**item.attributes, **(data.get("attributes") or {})}
    if data.get("source") == "api":
        item.attributes["api_import"] = True  # unofficial interface, shown on the detail page
    else:
        item.attributes.pop("api_import", None)
    if data.get("costs") and not skip_costs:
        if tentative:
            item.attributes["costs_observed"] = True
        else:
            item.attributes.pop("costs_observed", None)
    if data.get("level_costs"):
        # costs per level, collected over several pastes; an older paste (reparse) does not replace a newer one
        stamp = paste.submitted_at.isoformat()
        known = dict(item.attributes.get("level_costs") or {})
        # what this same paste stored before under another level is dropped (reparse after a parser fix)
        known = {k: v for k, v in known.items() if v.get("at") != stamp or k in data["level_costs"]}
        for level, entry in data["level_costs"].items():
            if (known.get(level) or {}).get("at", "") <= stamp:
                known[level] = {**entry, "at": stamp}
        item.attributes["level_costs"] = known
    item.is_placeholder = False
    item.source_paste = paste
    item.last_confirmed = timezone.now()
    item.save()

    if data.get("costs") and not skip_costs:
        item.costs.all().delete()
        for raw_name, amount in data["costs"].items():
            resource = Resource.for_name(raw_name)
            Cost.objects.update_or_create(item=item, resource=resource, defaults={"amount": amount})
    elif data.get("level_costs") and not skip_costs:
        _fix_base_costs(item, data["level_costs"])

    _sync_owned(paste.submitted_by, item, data.get("owned"), paste, data.get("owned_count"))

    _replace_statements(item, data)
    # old placeholders with a cut-off or slightly different name of this item are dropped (user, 2026-12-27)
    drop_similar_placeholders(TechItem, only_for=item)

    after = _snapshot(item)
    changes = {
        key: {"vorher": before.get(key), "nachher": value}
        for key, value in after.items()
        if before and before.get(key) != value
    }
    if created or not before:
        TechItemRevision.objects.create(item=item, paste=paste, changes={"neu": True})
        return Outcome("created", "", item.get_absolute_url())
    if changes:
        TechItemRevision.objects.create(item=item, paste=paste, changes=changes)
        return Outcome("updated", "geändert: " + ", ".join(changes), item.get_absolute_url())
    return Outcome("unchanged", "", item.get_absolute_url())


@handles("research_overview")
def save_research_overview(record, paste):
    created = categorized = done = 0
    for entry in record.data["items"]:
        item = TechItem.find(entry["name"], TechItem.Kind.RESEARCH)
        if item is None:
            item = TechItem.get_or_placeholder(entry["name"], TechItem.Kind.RESEARCH)
            created += 1
        changed = []
        if entry.get("category") and not item.category:
            item.category = entry["category"][:100]
            changed.append("category")
        if entry.get("evo") is not None and "evo" not in item.attributes:
            item.attributes = {**item.attributes, "evo": entry["evo"]}
            changed.append("attributes")
        if changed:
            item.save(update_fields=changed)
            categorized += 1
        if entry.get("status") is not None:
            is_done = entry["status"] == "done"
            done += is_done
            _sync_owned(paste.submitted_by, item, is_done, paste)
    message = f"{done} als erforscht markiert"
    if created:
        message += f", {created} neu im Techtree (ohne Details)"
    if categorized:
        message += f", {categorized} ergänzt"
    return Outcome("updated" if created or categorized or done else "unchanged", message, "/techtree/")
