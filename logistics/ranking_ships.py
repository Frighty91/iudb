"""Ship transfers in the transfer ranking ("Schiffsübergabe berücksichtigen").

Fleeters build ships and hand them over to other players. With the option on, every
handed-over ship that an admin ticked under Administration → Rankingauswertung counts with
its building costs per resource (count × costs): for the fleeter as sent, for the receiver as
received. Costs come from the tech tree; the admin page can override each resource.
"""

from __future__ import annotations

from types import SimpleNamespace

from techtree.models import Cost, Resource, TechItem
from techtree.ships import group_by_ship_type, offered_ships, ship_for_name

from .models import RankingShip, TransferShip

# Resources of the transfer ranking, in this order.
RANKING_RESOURCES = ["eisen", "stahl", "vv4a", "chemie", "eis", "wasser", "energie", "credits"]


def resource_columns() -> list[SimpleNamespace]:
    """Key and name of every ranking resource, also before the database knows it."""
    names = dict(Resource.objects.filter(key__in=RANKING_RESOURCES).values_list("key", "name"))
    labels = {key: name for key, name, _ in Resource.ALIASES.values()}
    return [SimpleNamespace(key=key, name=names.get(key) or labels.get(key, key)) for key in RANKING_RESOURCES]


def techtree_costs() -> dict[int, dict[str, int]]:
    """{ship pk: {resource key: amount}} from the tech tree."""
    costs: dict[int, dict[str, int]] = {}
    rows = Cost.objects.filter(item__kind="ship", resource__key__in=RANKING_RESOURCES).values_list(
        "item_id", "resource__key", "amount"
    )
    for ship_id, key, amount in rows:
        costs.setdefault(ship_id, {})[key] = amount
    return costs


def effective_costs(setting, known: dict[str, int] | None) -> dict[str, int]:
    """Tech-tree costs with the admin's own values on top; only amounts above 0."""
    costs = dict(known or {})
    for key, amount in ((setting.costs if setting else None) or {}).items():
        if key in RANKING_RESOURCES and amount is not None:
            costs[key] = int(amount)
    return {key: amount for key, amount in costs.items() if amount > 0}


def ship_cost_values() -> dict[int, dict[str, int]]:
    """{ship pk: {resource key: costs per ship}} for every ship that counts in the ranking."""
    known = techtree_costs()
    values = {}
    for setting in RankingShip.objects.filter(included=True):
        costs = effective_costs(setting, known.get(setting.ship_id))
        if costs:
            values[setting.ship_id] = costs
    return values


def ship_rows(transfers):
    """Yield (transfer, ship name, count, {resource key: amount}) for every handed-over ship that counts."""
    values = ship_cost_values()
    if not values:
        return
    names = dict(TechItem.objects.filter(pk__in=values).values_list("pk", "name"))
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
            costs = {key: row.count * amount for key, amount in values[ship_id].items()}
            yield row.transfer, names.get(ship_id, row.ship_name), row.count, costs


def settings_groups(resources):
    """[(group, [{ship, included, standard, cells: [{resource, value, known}]}])] for the admin page.

    ``standard``: no own costs, the ship counts with the tech-tree costs."""
    known = techtree_costs()
    settings = {setting.ship_id: setting for setting in RankingShip.objects.all()}
    entries = []
    for ship in offered_ships():
        setting = settings.get(ship.pk)
        own = (setting.costs if setting else None) or {}
        ship_known = known.get(ship.pk, {})
        cells = [{"resource": res, "value": own.get(res.key), "known": ship_known.get(res.key)} for res in resources]
        entries.append(
            {"ship": ship, "included": bool(setting and setting.included), "standard": not own, "cells": cells}
        )
    return group_by_ship_type(entries, name=lambda entry: entry["ship"].name)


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
