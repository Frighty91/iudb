"""Which ship items iudb offers.

The research overview lists every ship as prototype research ("Prototypen") with its display name.
Ship items are offered (orders, offers, sitter orders, tech tree list, path planner) only if they
match such a prototype. Ship items with internal names ("slayer", "systrans") that were not merged
or renamed yet (see merge.py) stay hidden. Without any known prototype, every ship with a display
name counts.
"""

from __future__ import annotations

import re

from .merge import _keys, base_name, is_provisional
from .models import TechItem, make_slug

PROTOTYPE_CATEGORY = "Prototypen"


def offered_ship_ids() -> set[int]:
    ships = [ship for ship in TechItem.objects.filter(kind=TechItem.Kind.SHIP) if not is_provisional(ship)]
    prototypes = {
        make_slug(name)
        for name in TechItem.objects.filter(
            kind=TechItem.Kind.RESEARCH, category__iexact=PROTOTYPE_CATEGORY
        ).values_list("name", flat=True)
    }
    if prototypes:
        ships = [ship for ship in ships if make_slug(ship.name) in prototypes]
    return {ship.pk for ship in ships}


def offered_ships():
    return TechItem.objects.filter(pk__in=offered_ship_ids()).order_by("name")


def ship_for_name(name: str):
    """The ship item for a name from a game page ("KIS-01 (Systemkolonieschiff)"): the one ship
    with this name, or with the same name without the type in brackets. None if unclear."""
    keys = {make_slug(name or ""), make_slug(base_name(name or ""))} - {""}
    if not keys:
        return None
    ships = [ship for ship in TechItem.objects.filter(kind=TechItem.Kind.SHIP) if not is_provisional(ship)]
    exact = [ship for ship in ships if make_slug(ship.name) == make_slug(name)]
    if len(exact) == 1:
        return exact[0]
    found = [ship for ship in ships if keys & _keys(ship.name)]
    return found[0] if len(found) == 1 else None


def hidden_ship_ids() -> set[int]:
    """Ship items that are not offered (internal names, ships without prototype)."""
    all_ships = set(TechItem.objects.filter(kind=TechItem.Kind.SHIP).values_list("pk", flat=True))
    return all_ships - offered_ship_ids()


# groups for forms, in this order; the type in brackets of the display name decides
SHIP_GROUPS = ["Transporter Klasse 1", "Transporter Klasse 2", "Koloschiffe", "Kriegsschiffe", "Sonden", "Sonstige"]
WARSHIP_WORDS = ("zerstörer", "korvette", "kreuzer", "fregatte", "jäger", "bomber", "schlachtschiff", "kriegsschiff")


def ship_group(name: str) -> str:
    """ "Systrans (Systemtransporter Klasse 1)" -> "Transporter Klasse 1", "Slayer (Zerstörer)" ->
    "Kriegsschiffe", "Crux (Systemtransporter Kolonisten)" -> "Koloschiffe", "Sonde X11" -> "Sonden"."""
    lower = (name or "").lower()
    if "kolon" in lower:
        return "Koloschiffe"
    match = re.search(r"transporter\s*klasse\s*(\d)", lower)
    if match:
        return f"Transporter Klasse {match.group(1)}"
    if any(word in lower for word in WARSHIP_WORDS):
        return "Kriegsschiffe"
    if "sonde" in lower or lower.split(" (")[0] in {"scout", "spion", "spionagesonde"}:
        return "Sonden"
    return "Sonstige"


def _group_order(label: str) -> tuple[int, str]:
    return (SHIP_GROUPS.index(label) if label in SHIP_GROUPS else len(SHIP_GROUPS) - 1, label)


def group_by_ship_type(entries, name=lambda entry: entry.name) -> list[tuple[str, list]]:
    """[(group, [entries])] in the order of SHIP_GROUPS; entries keep their order inside a group."""
    groups: dict[str, list] = {}
    for entry in entries:
        groups.setdefault(ship_group(name(entry)), []).append(entry)
    return sorted(groups.items(), key=lambda item: _group_order(item[0]))
