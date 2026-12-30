"""Buildings (page "Gebäude")."""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .tech_common import parse_cost_line, parse_names, split_sections, strip_symbols
from .util import parse_int

START_RE = re.compile(r"^\W*(?:Ausblenden|Einblenden)\s*$", re.IGNORECASE)
STATUS_RE = re.compile(r"^(?:🔒|⏳)|^Bauauftrag angenommen", re.IGNORECASE)
LIMIT_RE = re.compile(r"Baulimit:\s*\d+\s*/\s*(\d+)\s*pro\s*(\w+)", re.IGNORECASE)
VISION_RE = re.compile(r"\+(\d+)\s*Systeme?", re.IGNORECASE)
# buildings with levels show "Stufe: 1 / 8 · Nächste: 2 · Planetenkapazität: 2 / 2" on one line
LEVEL_INLINE_RE = re.compile(r"Stufe:\s*(\d+)\s*/\s*(\d+)", re.IGNORECASE)
NEXT_INLINE_RE = re.compile(r"Nächste:\s*(\d+)", re.IGNORECASE)
LABELS = {
    "vorhanden": "owned",
    "stufe": "level",
    "nächste": "next",
    "produktion": "production",
    "bringt": "brings",
    "forschungsbonus": "research_bonus",
    "sichtweite": "vision",
    "wohnplätze": "housing",
    "betriebskosten": "upkeep",
    "verbrauch": "consumption",
    "verbrauch bei volllast": "consumption",
    "zufriedenheit": "happiness",
    "kosten": "costs_now",
    "beschreibung": "description",
    "grundkosten": "base_costs",
    "aktuelle baukosten": "current_costs",
    "grundbauzeit": "base_duration",
    "aktuelle bauzeit": "current_duration",
    "fertige ausbaustufe": "done_level",
    "nächster ausbau": "next_build",
    "ausbauvorschau": "preview",
    "ausbaustufen": "levels",
    "punkte": "points",
    "forschungsvoraussetzungen": "requires_research",
    "gebäudevoraussetzungen": "requires_building",
    "es fehlt": "missing",
}
EFFECT_SECTIONS = [
    ("production", ""),
    ("brings", "Bringt: "),
    ("research_bonus", ""),
    ("vision", "Sichtweite: "),
    ("housing", "Wohnplätze: "),
    ("upkeep", "Betriebskosten: "),
    ("consumption", "Verbrauch: "),
    ("happiness", "Zufriedenheit: "),
]


def _raw_lines(text: str) -> list[str]:
    lines = []
    for raw in text.replace("\u00a0", " ").splitlines():
        line = raw.strip()
        if line and line.lower() not in ("i", "ⓘ"):
            lines.append(line)
    return lines


def _category_headers(lines: list[str]) -> dict[int, str]:
    """Line index -> category for section headers of the form name / count / ▲ or ▼."""
    headers = {}
    for index in range(len(lines) - 2):
        if lines[index + 1].isdigit() and lines[index + 2] in ("▲", "▼"):
            headers[index] = strip_symbols(lines[index])
    return headers


def _parse_levels(lines: list[str]) -> list[dict]:
    if not lines:
        return []
    header = re.split(r"\t+|\s{2,}", lines[0])
    rows = []
    for line in lines[1:]:
        cells = re.split(r"\t+|\s{2,}", line)
        if not cells or not cells[0].isdigit():
            break
        row = {}
        for column, cell in zip(header, cells, strict=False):
            value = parse_int(cell)
            row[column] = value if value is not None else cell
        rows.append(row)
    return rows


def _clean(values: list[str]) -> list[str]:
    return [strip_symbols(v) for v in values if strip_symbols(v) not in ("", "–", "-")]


def _parse_building(name: str, category: str, lines: list[str]) -> ParsedRecord:
    lines = [line for line in lines if not STATUS_RE.match(line)]
    _, sections = split_sections(lines, LABELS)

    attributes: dict = {}
    owned = None
    owned_count = 0
    current_level = None
    level_text = " ".join(sections.get("level", []) or sections.get("done_level", []))
    level_match = re.search(r"(\d+)\s*/\s*(\d+)", level_text)
    if not level_match:
        # the level line on one line: without this, a member with level 1 stored the costs of level 2 as the
        # building's costs (user, 2026-12-26: Kolonisationszentrum showed level 2)
        level_match = next((m for m in map(LEVEL_INLINE_RE.search, lines) if m), None)
    if level_match:
        current_level = int(level_match.group(1))
        attributes["max_level"] = int(level_match.group(2))
        owned = current_level > 0
        owned_count = current_level
    # the level the shown costs are for: "Nächste: 2". The game can show "Stufe: 0 / 8 · Nächste: 2" while level 1
    # is being built (user, 2026-12-28: the Kolonisationszentrum then stored the costs of level 2 as level 1);
    # "Nächste" decides, the current level only when it is missing
    next_level = parse_int(" ".join(sections.get("next", [])[:1]))
    if next_level is None:
        next_level = next((int(m.group(1)) for m in map(NEXT_INLINE_RE.search, lines) if m), None)
    if sections.get("owned"):
        count = parse_int(sections["owned"][0])
        if count is not None:
            owned = count > 0
            owned_count = count

    vision_per_unit = 0
    if sections.get("vision"):
        vm = VISION_RE.search(" ".join(sections["vision"]))
        if vm:
            vision_per_unit = int(vm.group(1))
    attributes["vision_bonus"] = vision_per_unit
    attributes["owned_count"] = owned_count
    attributes["vision_total"] = owned_count * vision_per_unit

    limit = LIMIT_RE.search(" ".join(lines))
    if limit:
        attributes["limit"] = int(limit.group(1))
        attributes["limit_scope"] = limit.group(2)
    points = parse_int(" ".join(sections.get("points", [])[:1]))
    if points is not None:
        attributes["points"] = points
    workers = next((line for line in lines if line.startswith("👥")), None)
    if workers and parse_int(workers) is not None:
        attributes["workers"] = parse_int(workers)
    levels = _parse_levels(sections.get("levels", []))
    if levels:
        attributes["levels"] = levels

    costs = parse_cost_line(" ".join(sections.get("base_costs", [])))
    duration = " ".join(sections.get("base_duration", [])[:1])
    costs_tentative = False
    # "Kosten" are the base costs only for the first level (or a building without levels nobody has yet)
    first_level = not current_level and next_level in (None, 1)
    if not costs and first_level:
        costs = parse_cost_line(" ".join(sections.get("costs_now", [])))
        costs_tentative = bool(owned)
    if not duration and first_level:
        duration = strip_symbols(next((line for line in lines if line.startswith("⏱")), "").split("👥")[0])
    if not costs and any(v.lower() == "kostenlos" for v in sections.get("costs_now", [])):
        attributes["free"] = True

    # costs of the next level (user, 2026-12-27: level choice in the tech tree): "Stufe: 2 / 6 · Nächste: 3" with
    # "Kosten" shows what level 3 costs (the next level is always one more); collected per level over several pastes
    level_costs = {}
    # buildings counted with "Vorhanden: 10" (Solarplatten) get more expensive per unit: "Kosten" then are those of
    # unit 11
    next_costs = parse_cost_line(" ".join(sections.get("costs_now", [])))
    next_number = None
    if level_match and next_level and next_level <= attributes["max_level"]:
        next_number = next_level
    elif level_match and current_level < attributes["max_level"]:
        next_number = current_level + 1
    elif not level_match and sections.get("owned") and owned_count is not None:
        next_number = owned_count + 1
    if next_costs and next_number:
        level_costs[str(next_number)] = {
            "costs": next_costs,
            "duration": strip_symbols(next((line for line in lines if line.startswith("⏱")), "").split("👥")[0]),
        }

    effects = []
    for section, prefix in EFFECT_SECTIONS:
        effects += [f"{prefix}{value}" for value in _clean(sections.get(section, []))]

    requires_known = "requires_research" in sections or "requires_building" in sections
    requires = []
    for line in sections.get("requires_research", []):
        requires += parse_names(line, "research")
    for line in sections.get("requires_building", []):
        requires += parse_names(line, "building")

    data = {
        "kind": "building",
        "name": name,
        "category": category,
        "description": "\n".join(sections.get("description", [])),
        "fp": None,
        "costs": costs,
        "costs_tentative": costs_tentative,
        "duration": duration,
        "requires": requires,
        "requires_known": requires_known,
        "enables": [],
        "effects": effects,
        "attributes": attributes,
        "owned": owned,
    }
    if level_costs:
        data["level_costs"] = level_costs
    warnings = []
    if (current_level or not first_level) and not costs:
        warnings.append("Kosten nur für die nächste Stufe sichtbar. Für die Grundkosten den Eintrag aufklappen.")
    elif not costs and not attributes.get("free"):
        warnings.append("Keine Baukosten gefunden.")
    elif costs_tentative:
        warnings.append("Kosten beobachtet (können mit der Anzahl steigen).")
    return ParsedRecord(kind="tech_item", label=f"Gebäude {name}", data=data, warnings=warnings)


SLOT_RE = re.compile(r"^BAUPLATZ\s+(\d+)$", re.IGNORECASE)
REMAINING_RE = re.compile(r"^(\d+):(\d{2}):(\d{2})\s+verbleibend$", re.IGNORECASE)
FINISH_RE = re.compile(r"^Fertig um (\d{1,2}):(\d{2}) Uhr(?:\s*\((\d{1,2})\.(\d{1,2})\.(\d{4})\))?$", re.IGNORECASE)


QUEUE_START_RE = re.compile(r"^BAUPLATZ\s*(\d+)", re.IGNORECASE)
QUEUE_ENTRY_RE = re.compile(
    r"^BAUPLATZ\s*(?P<slot>\d+)\s*(?P<status>Im Bau|Warteschlange)\s*(?P<name>.+?)\s*"
    r"(?:(?P<days>\d+)\s*T(?:ag|age)?\.?\s*)?"
    r"(?P<h>\d{1,2}):(?P<m>\d{2}):(?P<s>\d{2})\s*verbleibend"
    r"(?:.*?Fertig um\s*(?P<hour>\d{1,2}):(?P<minute>\d{2})\s*Uhr"
    r"(?:\s*\((?P<day>\d{1,2})\.(?P<month>\d{1,2})\.(?P<year>\d{4})\))?)?",
    re.IGNORECASE,
)


def parse_build_queue(text: str) -> list[dict]:
    """The building queue at the top of the buildings page ("BAUPLATZ 01", "Im Bau", name,
    "05:29:08 verbleibend", "Fertig um 01:55 Uhr (23.12.2026)"), one cell per line or glued
    ("BAUPLATZ 01Im BauEnergielager01:36:56 verbleibend…"). Each entry: slot, status, name, the
    seconds until it is finished and the finishing clock time ``finish`` as (hour, minute, day, month,
    year); day, month and year are None when the game shows no date (finished on the day of the copy).
    Free slots are skipped. Not part of ``parse()``; the start planner reads it from the stored paste."""
    lines = [line.strip() for line in _raw_lines(text)]
    queue = []
    for index, line in enumerate(lines):
        if not QUEUE_START_RE.match(line):
            continue
        chunk = [line]
        for following in lines[index + 1 : index + 10]:
            if QUEUE_START_RE.match(following):
                break
            chunk.append(following)
        match = QUEUE_ENTRY_RE.match(" ".join(x for x in chunk if x))
        if not match:
            continue
        g = match.groupdict()
        finish = (int(g["hour"]), int(g["minute"]), *(int(g[k]) if g[k] else None for k in ("day", "month", "year")))
        queue.append(
            {
                "slot": int(g["slot"]),
                "status": g["status"],
                "name": strip_symbols(g["name"]),
                "remaining_seconds": int(g["days"] or 0) * 86400 + int(g["h"]) * 3600 + int(g["m"]) * 60 + int(g["s"]),
                "finish": finish if g["hour"] else None,
            }
        )
    return queue


@register
class BuildingInfoParser(Parser):
    key = "building_info"
    label = "Gebäude (Liste oder aufgeklappt)"
    version = 7

    def recognize(self, text: str) -> float:
        starts = len(re.findall(r"^\W*(?:Ausblenden|Einblenden)\s*$", text, re.MULTILINE))
        if not starts:
            return 0.0
        if "GEBÄUDEKOMPLEX" in text or "Gebäudeausbau" in text:
            return 0.92
        hits = sum(
            bool(re.search(p, text, re.MULTILINE))
            for p in (r"^Kosten\s*$", r"^Beschreibung\s*$", r"^Vorhanden:\s*$", r"^Stufe:\s*$")
        )
        return 0.9 if hits >= 2 else 0.3

    def parse(self, text: str) -> ParseResult:
        lines = _raw_lines(text)
        headers = _category_headers(lines)
        starts = [i for i, line in enumerate(lines) if i > 0 and START_RE.match(line)]
        result = ParseResult()
        for n, start in enumerate(starts):
            end = starts[n + 1] - 1 if n + 1 < len(starts) else len(lines)
            category = next((headers[i] for i in sorted(headers, reverse=True) if i < start), "")
            block_end = min([i for i in headers if start < i < end] + [end])
            block = lines[start + 1 : block_end]
            has_data = any(
                strip_symbols(line).lower().rstrip(":") in ("grundkosten", "kosten", "vorhanden", "stufe")
                for line in block
            )
            if not has_data:
                continue
            result.records.append(_parse_building(strip_symbols(lines[start - 1]), category, block))
        if not result.records:
            result.warnings.append("Kein Gebäude mit Details gefunden.")
        return result
