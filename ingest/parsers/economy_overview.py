"""Economy page ("Wirtschaft", Produktion & Verbrauch) copied without the sidebar.

Only the content area of the page (user, 2026-12-30)::

    PLANETENVERWALTUNG
    Wirtschaft
    Wirtschaftsübersicht von Systrodox
    💰 Gesamtwirtschaft
    Globaler Creditkontostand
    12.200,8 Cr
    Nettoertrag aller Planeten pro Stunde
    +2,51 Cr/h
    PLANET	STEUERSATZ	EINNAHMEN/H	SOZIALKOSTEN/H	NETTO/H
    Systrodox	5 %	+20,03	−6,18	+13,85
    …
    🏗️ Gebäudeübersicht
    ⛓️ Eisen
    30.037
    +1.290/h
    …

It becomes the planet status of the named planet (amounts and hourly production; the handler keeps storage,
satisfaction and research points of the planet's previous status). With the sidebar on the page (phone copies)
the sidebar's status counts and the page adds the planet name.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .planet_status import parse_status
from .util import clean_lines, parse_float, parse_int

TITLE_RE = re.compile(r"^Wirtschaftsübersicht von (.+)$")
RATE_RE = re.compile(r"^([+\-−]?[\d.,]+)\s*/h$")
CREDITS_RE = re.compile(r"^([\d.,]+)\s*Cr$")
NET_RE = re.compile(r"^([+\-−]?[\d.,]+)\s*Cr/h$")
NUM = r"[+\-−]?[\d.,]+"
TAX_ROW_RE = re.compile(rf"^(?P<name>.+?)\s+(?P<tax>\d+)\s*%\s+(?P<income>{NUM})\s+(?P<social>{NUM})\s+(?P<net>{NUM})$")
RESOURCES = ("Eisen", "Stahl", "VV4A", "Chemie", "Eis", "Wasser", "Energie", "Bevölkerung")


def _float(text: str) -> float | None:
    return parse_float(text.replace("−", "-").lstrip("+"))


def parse_economy(text: str) -> dict | None:
    lines = clean_lines(text)
    title = next((TITLE_RE.match(line) for line in lines if TITLE_RE.match(line)), None)
    if title is None:
        return None
    data: dict = {"active_planet_name": title.group(1).strip()[:100], "resources": {}, "planets": []}
    for index, line in enumerate(lines):
        if line == "Globaler Creditkontostand" and index + 1 < len(lines):
            credits = CREDITS_RE.match(lines[index + 1])
            net = NET_RE.match(lines[index + 3]) if index + 3 < len(lines) else None
            if credits:
                data["resources"]["Credits"] = {
                    "amount": parse_int(credits.group(1).split(",")[0]),
                    "per_hour": _float(net.group(1)) if net else None,
                }
        row = TAX_ROW_RE.match(line)
        if row and row.group("name") != "PLANET":
            data["planets"].append(
                {
                    "name": row.group("name").strip(),
                    "tax": int(row.group("tax")),
                    "income": _float(row.group("income")),
                    "social": _float(row.group("social")),
                    "net": _float(row.group("net")),
                }
            )
    start = lines.index("🏗️ Gebäudeübersicht") if "🏗️ Gebäudeübersicht" in lines else 0
    for index in range(start, len(lines) - 2):
        name = re.sub(r"^[^A-Za-zÄÖÜäöü]+", "", lines[index]).strip()
        rate = RATE_RE.match(lines[index + 2])
        if name in RESOURCES and rate and name not in data["resources"]:
            data["resources"][name] = {"amount": parse_int(lines[index + 1]), "per_hour": _float(rate.group(1))}
    return data if data["resources"] else None


@register
class EconomyOverviewParser(Parser):
    key = "economy_overview"
    label = "Wirtschaftsübersicht"
    version = 2

    def recognize(self, text: str) -> float:
        if "Wirtschaftsübersicht von" not in text or "Gesamtwirtschaft" not in text:
            return 0.0
        return 0.9 if parse_economy(text) else 0.0

    def parse(self, text: str) -> ParseResult:
        data = parse_economy(text)
        if data is None:
            return ParseResult(records=[])
        # with the sidebar on the page (also phone copies, user, 2026-12-30) its fuller status counts; the
        # page adds the planet name and the tax table
        sidebar = parse_status(text)
        if sidebar:
            if not sidebar.get("homeworld_name") and "galaxy" not in sidebar:
                sidebar["active_planet_name"] = data["active_planet_name"]
            sidebar["planets"] = data["planets"]
            data = sidebar
        name = data.get("planet_name") or data.get("active_planet_name") or data.get("homeworld_name") or "?"
        return ParseResult(records=[ParsedRecord(kind="planet_status", label=f"Wirtschaft {name}", data=data)])
