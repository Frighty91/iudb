"""Data for the bookmarklet "aktuelle Bestellung ausfüllen" (see docs/fleet-bookmarklet.md).

The order page offers "Für Flotte kopieren": it puts a small JSON object on the clipboard, which the
bookmarklet reads on the game's fleet page to fill the form. iudb never contacts the game.
"""

from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings

BOOKMARKLET_SOURCE = Path(settings.BASE_DIR) / "core" / "static" / "iudb" / "js" / "fleet-bookmarklet.js"

MISSION_RESOURCES = "Transportieren"
MISSION_SHIPS = "Übergeben"


def fleet_payloads(order, lines) -> list[dict]:
    """One clipboard payload per kind of order line (resources, ships) with the remaining amounts."""
    resources = {line.resource.name: line.remaining for line in lines if line.resource_id and line.remaining}
    ships = {line.ship.name: line.remaining for line in lines if line.ship_id and line.remaining}
    payloads = []
    for label, mission, items, key in (
        ("Ressourcen", MISSION_RESOURCES, resources, "resources"),
        ("Schiffe", MISSION_SHIPS, ships, "ships"),
    ):
        if not items:
            continue
        data = {
            "iudb": "fleet-order",
            "v": 1,
            "order": order.pk,
            "target": [order.galaxy, order.system, order.position],
            "mission": mission,
            key: items,
        }
        payloads.append({"label": label, "mission": mission, "json": json.dumps(data, ensure_ascii=False)})
    return payloads


def bookmarklet_href() -> str:
    """The bookmarklet as a javascript: link (lines with // comments dropped, one line)."""
    from urllib.parse import quote

    lines = BOOKMARKLET_SOURCE.read_text(encoding="utf-8").splitlines()
    code = " ".join(line.strip() for line in lines if line.strip() and not line.strip().startswith("//"))
    return "javascript:" + quote(code, safe="():;,=+'*!~/[]{}<>&|?@$#.-_")
