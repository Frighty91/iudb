"""Data for the bookmarklet "aktuelle Bestellung ausfüllen" (see docs/fleet-bookmarklet.md).

On the order page the supplier enters what he can send, fixes the amounts and copies them ("… für
Flotte kopieren"): a small JSON object on the clipboard, which the bookmarklet reads on the game's
fleet page to fill the form. iudb never contacts the game.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from django.conf import settings

BOOKMARKLET_SOURCE = Path(settings.BASE_DIR) / "core" / "static" / "iudb" / "js" / "fleet-bookmarklet.js"

MISSION_RESOURCES = "Transportieren"
MISSION_SHIPS = "Übergeben"


RANGE_RE = re.compile(r"(\d+):(\d+)\s*bis\s*(\d+):(\d+)")


def in_visibility(visibility_range: str, galaxy: int, system: int) -> bool | None:
    """Whether a system lies in a member's Sichtweite ("3:84 bis 3:110, 4:1 bis 4:12").

    None when no range is known, so the caller shows no warning.
    """
    ranges = RANGE_RE.findall(visibility_range or "")
    if not ranges:
        return None
    target = (galaxy, system)
    for g1, s1, g2, s2 in ranges:
        start, end = sorted([(int(g1), int(s1)), (int(g2), int(s2))])
        if start <= target <= end:
            return True
    return False


def fleet_order(order) -> str:
    """Order number and target for the delivery form; app.js adds the amounts the supplier fixed."""
    return json.dumps(
        {
            "order": order.pk,
            "target": [order.galaxy, order.system, order.position],
            "missions": {"resources": MISSION_RESOURCES, "ships": MISSION_SHIPS},
        }
    )


def bookmarklet_href() -> str:
    """The bookmarklet as a javascript: link (lines with // comments dropped, one line)."""
    from urllib.parse import quote

    lines = BOOKMARKLET_SOURCE.read_text(encoding="utf-8").splitlines()
    code = " ".join(line.strip() for line in lines if line.strip() and not line.strip().startswith("//"))
    return "javascript:" + quote(code, safe="():;,=+'*!~/[]{}<>&|?@$#.-_")
