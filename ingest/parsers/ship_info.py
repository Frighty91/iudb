"""Ship detail page from the shipyard ("Werft" → "Schiffbau", click on a ship).

Layout (as of 2026-12-22)::

    Lurch (Systemtransporter Klasse 2)
    Da sich Eis, Wasser und Energie nur bedingt … Warum wohl?
    Forschung abgeschlossen
    Baukosten
    Stahl
    1.250
    …
    Besatzung
    15
    Bauzeit
    06:00:00
    Voraussetzungen
    Forschungen
    Lurch systemtransporter klasse 2
    Werften
    Kleine orbitale Werft
    …
    Technische Daten / Zivile Daten / Kampfdaten / Effektivität: "label" and value lines
    Vorgesehene Aktionen
    Transport
    …
    Katalogwerte ohne individuelle Baukosten- und Bauzeitboni.

A copy of the whole shipyard page starts with the ship list; the open ship follows
"Zurück zur Schiffsübersicht". Requirements are not stored: the page names the prototype
research by an internal name ("Systrans1") and lists alternative shipyards, which the tech
tree cannot express as requirements.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_int

END_MARKER = "Katalogwerte ohne individuelle Baukosten- und Bauzeitboni."
SECTIONS = ("Baukosten", "Bauzeit", "Voraussetzungen", "Technische Daten", "Zivile Daten", "Kampfdaten")
STAT_SECTIONS = {"Technische Daten": "technical", "Zivile Daten": "civil", "Kampfdaten": "combat"}
STOP = {
    "Effektivität",
    "Besonderheiten",
    "Vorgesehene Aktionen",
    "Voraussetzungen",
    "Technische Daten",
    "Zivile Daten",
    "Kampfdaten",
    END_MARKER,
}


def _pairs(lines: list[str]) -> dict[str, str]:
    """Label and value on alternate lines."""
    return {lines[i]: lines[i + 1] for i in range(0, len(lines) - 1, 2)}


def _block(lines: list[str], heading: str) -> list[str]:
    if heading not in lines:
        return []
    start = lines.index(heading) + 1
    end = next((i for i in range(start, len(lines)) if lines[i] in STOP), len(lines))
    return lines[start:end]


def _name(lines: list[str], costs_at: int) -> tuple[str, str]:
    """(name, status) above "Baukosten": the status line, the description, then the name."""
    if "Zurück zur Schiffsübersicht" in lines[:costs_at]:
        start = lines.index("Zurück zur Schiffsübersicht") + 1
        if start < costs_at:
            return lines[start], lines[costs_at - 1]
    index = costs_at - 2  # skip the status line ("Forschung abgeschlossen")
    while index >= 0 and (lines[index].endswith((".", "!", "?")) or len(lines[index]) > 100):
        index -= 1
    return (lines[index] if index >= 0 else ""), lines[costs_at - 1]


@register
class ShipInfoParser(Parser):
    key = "ship_info"
    label = "Schiff (Werft, Detailansicht)"
    version = 1

    def recognize(self, text: str) -> float:
        if END_MARKER in text and re.search(r"^\s*Baukosten\s*$", text, re.MULTILINE):
            return 0.9
        return 0.0

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        result = ParseResult()
        if "Baukosten" not in lines:
            return result
        costs_at = lines.index("Baukosten")
        name, status = _name(lines, costs_at)
        if not name:
            result.warnings.append("Schiffsname nicht erkannt.")
            return result

        costs: dict[str, int] = {}
        attributes: dict = {}
        cost_lines = lines[costs_at + 1 : lines.index("Bauzeit") if "Bauzeit" in lines else len(lines)]
        for label, value in _pairs(cost_lines).items():
            amount = parse_int(value)
            if amount is None:
                continue
            if label == "Besatzung":
                attributes["crew"] = amount
            else:
                costs[label] = amount

        duration = ""
        if "Bauzeit" in lines and lines.index("Bauzeit") + 1 < len(lines):
            duration = lines[lines.index("Bauzeit") + 1]
            if duration in SECTIONS:
                duration = ""

        for heading, key in STAT_SECTIONS.items():
            values = _pairs(_block(lines, heading))
            if values:
                attributes[key] = values
        actions = _block(lines, "Vorgesehene Aktionen")
        if actions:
            attributes["actions"] = actions

        description = lines[costs_at - 2] if costs_at >= 2 and lines[costs_at - 2] != name else ""
        data = {
            "kind": "ship",
            "name": name,
            "category": "",
            "description": description,
            "fp": None,
            "costs": costs,
            "duration": duration,
            "requires": [],
            "requires_known": False,  # keep known requirements, see module docstring
            "enables": [],
            "effects": [],
            "attributes": attributes,
        }
        warnings = [] if costs else ["Keine Baukosten gefunden."]
        if status and not status.startswith("Forschung"):
            attributes["status"] = status[:100]
        result.records.append(ParsedRecord(kind="tech_item", label=f"Schiff {name}", data=data, warnings=warnings))
        return result
