"""Planet status in the sidebar of almost every game page ("PLANETENSTATUS")."""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_coords, parse_float, parse_int

RATE_RE = re.compile(r"^(?P<head>.*?)\((?P<rate>[^()]*)/h\)$")
RATE_ONLY_RE = re.compile(r"^\((?P<rate>[^()]*)/h\)$")
PERCENT_TAIL_RE = re.compile(r"\d[\d.,]*\s*%.*$")
STORE_RE = re.compile(r"^[^A-Za-zÄÖÜäöüß]*(?P<name>[A-Za-zÄÖÜäöüß][\wÄÖÜäöüß/ .]*?)\s+(?P<value>∞|[\d.,]+)$")
POPULATION_RE = re.compile(
    r"(?:Frei:\s*)?([\d.,]+)\s*/\s*(?:Gesamt:\s*)?([\d.,]+)\s*/\s*(?:Maximal:\s*)?([\d.,]+)",
    re.IGNORECASE,
)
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
    active = _index(lines, "AKTIVER PLANET")
    if active is not None and active + 1 < len(lines):
        parsed = _extract_bracket_planet(lines[active + 1])
        if parsed:
            (data["galaxy"], data["system"], data["position"]), data["planet_name"] = parsed
            return

    overview = _index(lines, "PLANETENÜBERSICHT")
    if overview is not None:
        for offset in range(1, 5):
            if overview + offset < len(lines):
                parsed = _extract_bracket_planet(lines[overview + offset])
                if parsed:
                    (data["galaxy"], data["system"], data["position"]), data["planet_name"] = parsed
                    return

    build = _index(lines, "AUSBAUSTATUS")
    if build is not None and build + 1 < len(lines):
        build_line = lines[build + 1]
        coords = parse_coords(build_line)
        if coords:
            data["galaxy"], data["system"], data["position"] = coords
            if "·" in build_line:
                data["planet_name"] = build_line.split("·", 1)[1].strip()[:100]
            return

    if active is not None:
        own_match = OWN_PLANETS_RE.match(lines[active + 1]) if active + 1 < len(lines) else None
        if own_match:
            data["own_planet_count"] = int(own_match.group(1))
        hw = _index(lines, "Heimatwelt", active)
        if hw is not None and hw + 1 < len(lines) and hw - active <= 6:
            data["homeworld_name"] = lines[hw + 1].strip()[:100]

def _store_resource(data: dict, name: str, rate: float | None, value_line: str, extra_line: str, percent_val: float | None) -> None:
    if name == "Zufriedenheit":
        percent = PERCENT_RE.search(value_line)
        data["satisfaction"] = _number(percent.group(1)) if percent else None
        data["satisfaction_per_hour"] = rate
        return

    if name == "Bevölkerung":
        pop_match = POPULATION_RE.search(value_line) or POPULATION_RE.search(extra_line)
        if pop_match:
            free, total, maximum = (parse_int(part) for part in pop_match.groups())
            data["population"] = {"free": free, "total": total, "max": maximum}
            data["resources"][name] = {"amount": total, "per_hour": rate}
            return

    data["resources"][name] = {"amount": parse_int(value_line), "per_hour": rate}
    if percent_val is not None:
        data["resources"][name]["percent"] = percent_val

def parse_status(text: str) -> dict | None:
    """The planet status block as a dict, or None if the text has none."""
    lines = clean_lines(text)
    start = _index(lines, "PLANETENSTATUS")
    if start is None:
        return None
    data: dict = {"resources": {}, "storage": {}, "bunker": {}}
    _detect_active_planet(lines, data)

    storage_at = _index(lines, "LAGER", start)
    end = storage_at if storage_at is not None else min(len(lines), start + 60)
    index = start + 1
    while index < end:
        line = lines[index]
        following = lines[index + 1] if index + 1 < len(lines) else ""
        if line.endswith("Forschungspunkte"):
            data["fp_per_hour"] = _number(following)
            index += 2
            continue

        # Fall 1: Desktop-Layout – Name und (+X/h) in derselben Zeile
        match = RATE_RE.match(line)
        if match and match.group("head").strip():
            head = re.sub(r"^[^A-Za-zÄÖÜäöüß]+", "", match.group("head"))
            percent = PERCENT_RE.search(head)
            name = PERCENT_TAIL_RE.sub("", head).strip()
            rate = _number(match.group("rate"))
            extra = lines[index + 2] if index + 2 < len(lines) else ""
            _store_resource(data, name, rate, following, extra, _number(percent.group(1)) if percent else None)
            index += 2
            continue

        # Fall 2: Neues Layout – Name in Zeile 1, optional % in Zeile 2, (+X/h) und Wert danach
        rate_next = RATE_ONLY_RE.match(following)
        after_next = lines[index + 2] if index + 2 < end else ""
        rate_after = RATE_ONLY_RE.match(after_next)
        percent_next = PERCENT_RE.search(following) if not rate_next else None

        if rate_next or (percent_next and rate_after):
            head = re.sub(r"^[^A-Za-zÄÖÜäöüß]+", "", line)
            percent_inline = PERCENT_RE.search(head)
            name = PERCENT_TAIL_RE.sub("", head).strip()
            pct_obj = percent_inline or percent_next
            pct_val = _number(pct_obj.group(1)) if pct_obj else None

            if rate_next:
                rate = _number(rate_next.group("rate"))
                val_line = lines[index + 2] if index + 2 < len(lines) else ""
                extra = lines[index + 3] if index + 3 < len(lines) else ""
                step = 3
            else:
                rate = _number(rate_after.group("rate"))
                val_line = lines[index + 3] if index + 3 < len(lines) else ""
                extra = lines[index + 4] if index + 4 < len(lines) else ""
                step = 4

            if name:
                _store_resource(data, name, rate, val_line, extra, pct_val)
                index += step
                continue

        index += 1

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
    version = 2

    def recognize(self, text: str) -> float:
        return 0.05 if "PLANETENSTATUS" in text and parse_status(text) else 0.0

    def parse(self, text: str) -> ParseResult:
        record = status_record(text)
        return ParseResult(records=[record] if record else [])
