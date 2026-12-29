"""Research overview (page "Forschung").

Each technology is shown as a card::

    Physik
    EVO 1
    Astronomie
    ✓ Abgeschlossen

Some PC copies run the category and the EVO line together ("PhysikEVO 1"); both forms are read.

Status: "✓ Abgeschlossen", "● Erforschbar", "◉ Forschung läuft" (others are kept verbatim).
Completed research is marked as owned for the submitting member (path planner). Unknown
technologies are created as placeholders with their category. Without "Abgeschlossene
Forschungen anzeigen" the completed cards are missing; missing cards are left unchanged.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .tech_common import strip_symbols
from .util import clean_lines

EVO_LINE_RE = re.compile(r"^EVO\s*(\d+)$", re.IGNORECASE)
# PC copy with the lines of a card run together (2026-12-29): "PhysikEVO 1" (category and EVO on one line)
JOINED_EVO_RE = re.compile(r"^(?P<category>[^\d]*[A-Za-zÄÖÜäöüß])\s*EVO\s*(?P<evo>\d+)$")
STATUS = {
    "abgeschlossen": "done",
    "erforschbar": "available",
    "forschung läuft": "running",
}


def _status(line: str) -> str | None:
    text = strip_symbols(line).lower()
    for key, value in STATUS.items():
        if text.startswith(key):
            return value
    if line[:1] in "✓●◉🔒✗○":
        return "other"  # unknown status, e.g. locked
    return None


def _category(line: str) -> str:
    """The category of a card; phone copies show it in capitals ("KOLONISATION" -> "Kolonisation")."""
    text = strip_symbols(line)
    return text.capitalize() if text.isupper() else text


@register
class ResearchOverviewParser(Parser):
    key = "research_overview"
    label = "Forschungsübersicht"
    version = 2

    def recognize(self, text: str) -> float:
        cards = len(re.findall(r"^\s*EVO\s*\d+\s*$", text, re.MULTILINE))
        cards += sum(1 for line in text.splitlines() if JOINED_EVO_RE.match(line.strip()))
        if cards >= 3 and re.search(r"Abgeschlossen|Erforschbar", text):
            return 0.8
        return 0.0

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        items = []
        seen = set()
        for index in range(1, len(lines) - 1):
            match = EVO_LINE_RE.match(lines[index])
            joined = None if match else JOINED_EVO_RE.match(lines[index])
            if not match and not joined:
                continue
            name = strip_symbols(lines[index + 1])
            if re.match(r"^\d+\s+Technologien", name, re.IGNORECASE):
                continue  # page header ("EVO 1 / 259 Technologien")
            status = _status(lines[index + 2]) if index + 2 < len(lines) else None
            if not name or name in seen:
                continue
            seen.add(name)
            items.append(
                {
                    "name": name,
                    "category": _category(joined.group("category") if joined else lines[index - 1]),
                    "evo": int(joined.group("evo") if joined else match.group(1)),
                    "status": status,
                }
            )
        result = ParseResult()
        if items:
            done = sum(1 for item in items if item["status"] == "done")
            result.records.append(
                ParsedRecord(
                    kind="research_overview",
                    label=f"Forschungsübersicht ({len(items)} Technologien, {done} abgeschlossen)",
                    data={"items": items},
                )
            )
        return result
