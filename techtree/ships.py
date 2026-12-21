"""Which ship items iudb offers.

The research overview lists every ship as prototype research ("Prototypen") with its display name.
Ship items are offered (orders, offers, sitter orders, tech tree list, path planner) only if they
match such a prototype. Ship items with internal names ("slayer", "systrans") that were not merged
or renamed yet (see merge.py) stay hidden. Without any known prototype, every ship with a display
name counts.
"""

from __future__ import annotations

from .merge import is_provisional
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


def hidden_ship_ids() -> set[int]:
    """Ship items that are not offered (internal names, ships without prototype)."""
    all_ships = set(TechItem.objects.filter(kind=TechItem.Kind.SHIP).values_list("pk", flat=True))
    return all_ships - offered_ship_ids()
