"""Planet status in the sidebar of almost every game page ("PLANETENSTATUS").
...
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_coords, parse_float, parse_int

RATE_RE = re.compile(r"^(?P<head>.*?)\((?P<rate>[^()]*)/h\)$")
PERCENT_TAIL_RE = re.compile(r"\d[\d.,]*\s*%.*$")
STORE_RE = re.compile(r"^[^A-Za-zÄÖÜäöüß]*(?P<name>[A-Za-zÄÖÜäöüß][\wÄÖÜäöüß/ .]*?)\s+(?P<value>∞|[\d.,]+)$")
POPULATION_RE = re.compile(r"Frei:\s*([\d.,]+)\s*/\s*Gesamt:\s*([\d.,]+)\s*/\s*Maximal:\s*([\d.,]+)", re.IGNORECASE)
PERCENT_RE = re.compile(r"([\d.,]+)\s*%")
OWN_PLANETS_RE = re.compile(r"^(\d+)\s+eigene\s+Planeten$", re.IGNORECASE)


def _number(text: str) -> float | None:
    return parse_float(text.replace("−", "-").replace("–", "-"))


def _index(lines: list[str], label: str, start: int = 0) -> int | None:
    for index in range(start, len(lines)):
        if lines[index] == label:
            return index
    return None


def _extract_bracket_planet(line: str) -> tuple[tuple[int, int, int], str] | None:
    """Parse '[3:97:5] Planet Name' into ((3, 97, 5), 'Planet Name')."""
    if not line.startswith("["):
        return None
    coords = parse_coords(line)
    if not coords:
        return None
    name = line.split("]", 1)[1].strip()[:100]
    return coords, name


def _detect_active_planet(lines: list[str], data: dict) -> None:
    """Find active planet coordinates & name across desktop and mobile layouts."""
    # 1. Standard desktop sidebar: AKTIVER PLANET -> [3:97:5] Name
    active = _index(lines, "AKTIVER PLANET")
    if active is not None and active + 1 < len(lines):
        parsed = _extract_bracket_planet(lines[active + 1])
        if parsed:
            (data["galaxy"], data["system"], data["position"]), data["planet_name"] = parsed
            return

    # 2. Mobile fallback on Heimatwelt / Planetenübersicht:
    #    PLANETENÜBERSICHT -> Planet -> [3:97:5] Name
    overview = _index(lines, "PLANETENÜBERSICHT")
    if overview is not None:
        for offset in range(1, 5):
            if overview + offset < len(lines):
                parsed = _extract_bracket_planet(lines[overview + offset])
                if parsed:
                    (data["galaxy"], data["system"], data["position"]), data["planet_name"] = parsed
                    return

    # 3. Mobile fallback via AUSBAUSTATUS -> 3-97-5 · Name
    build = _index(lines, "AUSBAUSTATUS")
    if build is not None and build + 1 < len(lines):
        build_line = lines[build + 1]
        coords = parse_coords(build_line)
        if coords:
            data["galaxy"], data["system"], data["position"] = coords
            if "·" in build_line:
                data["planet_name"] = build_line.split("·", 1)[1].strip()[:100]
            return

    # 4. Last resort (other pages on mobile): grab homeworld name from sidebar
    #    ◈ -> Heimatwelt -> Frightys Heimatwelt
    if active is not None:
        own_match = OWN_PLANETS_RE.match(lines[active + 1]) if active + 1 < len(lines) else None
        if own_match:
            data["own_planet_count"] = int(own_match.group(1))
        hw = _index(lines, "Heimatwelt", active)
        if hw is not None and hw + 1 < len(lines) and hw - active <= 6:
            data["homeworld_name"] = lines[hw + 1].strip()[:100]


def parse_status(text: str) -> dict | None:
    """The planet status block as a dict, or None if the text has none."""
    lines = clean_lines(text)
    start = _index(lines, "PLANETENSTATUS")
    if start is None:
        return None
    data: dict = {"resources": {}, "storage": {}, "bunker": {}}
    _detect_active_planet(lines, data)

    storage_at = _index(lines, "LAGER", start)
    end = storage_at if storage_at is not None else min(len(lines), start + 40)
    index = start + 1
    while index < end:
        line = lines[index]
        following = lines[index + 1] if index + 1 < len(lines) else ""
        match = RATE_RE.match(line)
        if line.endswith("Forschungspunkte"):
            data["fp_per_hour"] = _number(following)
            index += 2
            continue
        if not match:
            index += 1
            continue
        head = re.sub(r"^[^A-Za-zÄÖÜäöüß]+", "", match.group("head"))
        percent = PERCENT_RE.search(head)
        name = PERCENT_TAIL_RE.sub("", head).strip()  # "Eis0,7% Eisabbau" -> "Eis"
        rate = _number(match.group("rate"))
        if name == "Zufriedenheit":
            percent = PERCENT_RE.search(following)
            data["satisfaction"] = _number(percent.group(1)) if percent else None
            data["satisfaction_per_hour"] = rate
        else:
            data["resources"][name] = {"amount": parse_int(following), "per_hour": rate}
            if name == "Bevölkerung" and index + 2 < len(lines):
                population = POPULATION_RE.search(lines[index + 2])
                if population:
                    free, total, maximum = (parse_int(part) for part in population.groups())
                    data["population"] = {"free": free, "total": total, "max": maximum}
            if percent:
                data["resources"][name]["percent"] = _number(percent.group(1))
        index += 2

    if storage_at is not None:
        target = data["storage"]
        for line in lines[storage_at + 1 : storage_at + 30]:
            if line == "BUNKER":
                target = data["bunker"]
                continue
            match = STORE_RE.match(line)
            if not match:
                break
            value = match.group("value")
            target[match.group("name").strip()] = None if value == "∞" else parse_int(value)
    if not data["resources"]:
        return None
    return data


def status_record(text: str) -> ParsedRecord | None:
    data = parse_status(text)
    if data is None:
        return None
    warnings = []
    if "galaxy" not in data:
        warnings.append("Aktiver Planet nicht erkannt.")
    coords = f"{data['galaxy']}:{data['system']}:{data['position']}" if "galaxy" in data else "?"
    return ParsedRecord(kind="planet_status", label=f"Planetenstatus {coords}", data=data, warnings=warnings)


@register
class PlanetStatusParser(Parser):
    key = "planet_status"
    label = "Planetenstatus"
    version = 1

    def recognize(self, text: str) -> float:
        # Only for pages without a parser of their own; every other parser scores higher.
        return 0.05 if "PLANETENSTATUS" in text and parse_status(text) else 0.0

    def parse(self, text: str) -> ParseResult:
        record = status_record(text)
        return ParseResult(records=[record] if record else [])
