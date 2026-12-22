"""Ship transfers in the transfer ranking ("Schiffsübergabe berücksichtigen").

Fleeters build ships for credits and hand them over to other players. With the option on,
every handed-over ship that an admin ticked under Administration → Rankingauswertung counts
with its credit costs: for the fleeter as sent, for the receiver as received.
"""

from __future__ import annotations

from techtree.models import Cost
from techtree.ships import group_by_ship_type, offered_ships, ship_for_name

from .models import RankingShip, TransferShip


def techtree_credits() -> dict[int, int]:
    """Credit costs per ship item from the tech tree."""
    return dict(Cost.objects.filter(item__kind="ship", resource__key="credits").values_list("item_id", "amount"))


def ship_credit_values() -> dict[int, int]:
    """{ship pk: credits per ship} for every ship that counts in the ranking."""
    known = techtree_credits()
    values = {}
    for setting in RankingShip.objects.filter(included=True):
        credits = setting.credits if setting.credits is not None else known.get(setting.ship_id)
        if credits:
            values[setting.ship_id] = credits
    return values


def ship_rows(transfers):
    """Yield (transfer, credits) for every handed-over ship that counts, within ``transfers``."""
    values = ship_credit_values()
    if not values:
        return
    resolved: dict[str, int | None] = {}
    for row in TransferShip.objects.filter(transfer__in=transfers, count__gt=0).select_related(
        "transfer", "transfer__sender", "transfer__receiver"
    ):
        ship_id = row.ship_id
        if ship_id is None:  # the tech tree may know the ship by now
            if row.ship_name not in resolved:
                ship = ship_for_name(row.ship_name)
                resolved[row.ship_name] = ship.pk if ship else None
            ship_id = resolved[row.ship_name]
        if ship_id in values:
            yield row.transfer, row.count * values[ship_id]


def settings_groups():
    """[(group, [(ship, setting, techtree credits)])] for the admin page."""
    known = techtree_credits()
    settings = {setting.ship_id: setting for setting in RankingShip.objects.all()}
    entries = [(ship, settings.get(ship.pk), known.get(ship.pk)) for ship in offered_ships()]
    return group_by_ship_type(entries, name=lambda entry: entry[0].name)


def unknown_ship_names() -> list[str]:
    """Ship names from transfer reports that match no offered ship."""
    offered = set(offered_ships().values_list("pk", flat=True))
    names = set()
    for name, ship_id in TransferShip.objects.values_list("ship_name", "ship_id").distinct():
        if ship_id in offered:
            continue
        ship = ship_for_name(name)
        if ship is None or ship.pk not in offered:
            names.add(name)
    return sorted(names, key=str.lower)
