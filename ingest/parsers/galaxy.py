"""Galaxy pages (menu "Galaxie – Universum erkunden").

Two pages, two parsers:

Galaxy map ("Galaxiekarte", one galaxy, as of 2026-12-09)::

    ← Zurück zur Galaxieübersicht
    Galaxie 3
    Sonnensystem suchen
    3-1
    · Unbekannt
    3-84
    ✧ Entdeckt
    Gelber Nebel
    3-102
    ✦ Sternentor
    3-42
    ✧ Entdeckt
    🏠 1 eigener Planet

"Unbekannt" only means the submitting player has not discovered the system yet, so it never
overrides what other members already saw.

Solar system ("Sonnensystem g-s")::

    Sonnensystem 3-42
    Zentralstern
    STELLARES SYSTEM
    System 3-42
    10 Himmelskörperpositionen
    Planet / Planetentyp / Objekttyp / Name / Allianztag / Planetenname / Punkte / Aktionen
    3
    Gesteinsplanet
    Heimatplanet
    SpielerM
    [TAG]
    Homeworld
    1.066
    Flotte versenden

Each position is a number line followed by six cells; free positions show "Unbesetzt" and "—".
Since 2026-12-10 the position cell may carry the number of own ships stationed there (an extra
number line after the position), and the alliance cell may carry the rank as "(HC)" after the tag.
Action links ("Flotte versenden", "Geosondierung") follow the cells and are skipped. A stargate
system shows "✦ Sternentor" instead of the planet table.

Since 2026-12-21 the copy may glue cells together (no line break between them)::

    PlanetPlanetentypObjekttypNameAllianztagPlanetennamePunkteAktionen
    1
    GesteinsplanetKolonie
    SpielerA
    [AllyB]
    (HC)Eisblume2
    Flotte versenden
    2
    Nichts—————
    3
    Gesteinsplanet—Unbesetzt———

Planet type and object type share one line (split at the known planet types), owner and tag keep
their own lines, and rank, planet name and points share the last line. Points are the trailing
number; a planet name ending in a digit cannot be told apart from the points, which gets a warning.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_int

SYSTEM_LINE_RE = re.compile(r"^(\d{1,2})-(\d{1,4})$")
MAP_GALAXY_RE = re.compile(r"^Galaxie (\d{1,2})$")
OWN_PLANETS_RE = re.compile(r"^\W*(\d+) eigene[rn]? Planet", re.IGNORECASE)
SYSTEM_HEAD_RE = re.compile(r"^Sonnensystem (\d{1,2})-(\d{1,4})$")
POSITIONS_RE = re.compile(r"^(\d{1,3}) Himmelskörperpositionen$", re.IGNORECASE)
TAG_RE = re.compile(r"^\[([^\]]{1,20})\]$")
RANK_RE = re.compile(r"^\(([A-Za-z]{1,4})\)$")
SHIPS_RE = re.compile(r"^\d{1,6}$")
# longest first, so "Gravitative Anomalie" is not cut short
PLANET_TYPES = sorted(
    [
        "Gesteinsplanet",
        "Eisplanet",
        "Gasriese",
        "Asteroidenfeld",
        "Nichts",
        "Ionensturm",
        "Elektrosturm",
        "Gravitative Anomalie",
        "Raumverzerrung",
    ],
    key=len,
    reverse=True,
)
LEADING_RANK_RE = re.compile(r"^\(([A-Za-z]{1,4})\)\s*")
TRAILING_POINTS_RE = re.compile(r"(\d{1,3}(?:\.\d{3})*)$")
DASH_CHARS = "—–‒-"
DASHES = {"—", "–", "-", "‒", ""}
FREE = "unbesetzt"
LEGEND = {"eigener planet", "fremder planet", "geosondiert"}
MAP_STATUS = {"unbekannt": "unknown", "entdeckt": "discovered", "sternentor": "stargate"}


def _strip_symbol(line: str) -> str:
    """'✧ Entdeckt' -> 'Entdeckt'."""
    return re.sub(r"^[^\w\[]+", "", line).strip()


def _cell(value: str) -> str:
    return "" if value.strip() in DASHES else value.strip()


@register
class GalaxyMapParser(Parser):
    key = "galaxy_map"
    label = "Galaxiekarte"
    version = 1

    def recognize(self, text: str) -> float:
        if "Galaxiekarte" not in text or not re.search(r"^\s*Galaxie \d+\s*$", text, re.MULTILINE):
            return 0.0
        systems = re.findall(r"^\s*\d{1,2}-\d{1,4}\s*$", text, re.MULTILINE)
        return 0.9 if len(systems) >= 3 else 0.0

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        result = ParseResult()
        galaxy = None
        start = 0
        for index, line in enumerate(lines):
            match = MAP_GALAXY_RE.match(line)
            if match:
                galaxy, start = int(match.group(1)), index + 1
                break
        if galaxy is None:
            result.warnings.append("Keine Galaxienummer gefunden.")
            return result

        systems: list[dict] = []
        warnings: list[str] = []
        current = None
        for line in lines[start:]:
            match = SYSTEM_LINE_RE.match(line)
            if match:
                if int(match.group(1)) != galaxy:
                    warnings.append(f"System {line} gehört nicht zu Galaxie {galaxy}; ignoriert.")
                    current = None
                    continue
                current = {"system": int(match.group(2)), "status": "", "label": "", "features": [], "own_planets": 0}
                systems.append(current)
                continue
            if current is None:
                continue
            if not current["label"]:
                label = _strip_symbol(line)
                current["label"] = label
                current["status"] = MAP_STATUS.get(label.lower(), "other")
                continue
            own = OWN_PLANETS_RE.match(line)
            if own:
                current["own_planets"] = int(own.group(1))
            else:
                current["features"].append(_strip_symbol(line))

        for system in systems:
            if system["status"] == "other":
                warnings.append(f"Unbekannter Systemstatus „{system['label']}“ bei {galaxy}-{system['system']}.")
        if systems:
            result.records.append(
                ParsedRecord(
                    kind="galaxy_map",
                    label=f"Galaxiekarte {galaxy} ({len(systems)} Systeme)",
                    data={"galaxy": galaxy, "systems": systems},
                    warnings=warnings,
                )
            )
        return result


@register
class SolarSystemParser(Parser):
    key = "galaxy_system"
    label = "Sonnensystem"
    version = 3

    def recognize(self, text: str) -> float:
        return 0.9 if re.search(r"^\s*Sonnensystem \d{1,2}-\d{1,4}\s*$", text, re.MULTILINE) else 0.0

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        result = ParseResult()
        head = None
        for index, line in enumerate(lines):
            match = SYSTEM_HEAD_RE.match(line)
            if match:
                head = index
                galaxy, system = int(match.group(1)), int(match.group(2))
                break
        if head is None:
            return result

        rest = lines[head + 1 :]
        # skip the "Weiter ›" navigation ("Weiter›" in one line since 2026-12-21); the next line names
        # the central object
        while rest and rest[0].lower().rstrip("›»> ").strip() in {"weiter", ""}:
            rest = rest[1:]
        center = rest[0] if rest else ""
        if center.lower() == "zentralstern" and len(rest) > 1:
            # nimmt z. B. "STELLARES SYSTEM" (oder ändere es zu "Zentralstern", falls dir das Wort lieber ist)
            center = rest[1].strip()
        data = {
            "galaxy": galaxy,
            "system": system,
            "center": center,
            "kind": "",
            "position_count": None,
            "planets": [],
        }
        warnings: list[str] = []
        label = f"System {galaxy}:{system}"

        if any(_strip_symbol(line).lower() == "sternentor" for line in rest[:3]):
            data["kind"] = "stargate"
            result.records.append(ParsedRecord(kind="galaxy_system", label=f"{label} (Sternentor)", data=data))
            return result

        table_start = None
        for index, line in enumerate(rest):
            match = POSITIONS_RE.match(line)
            if match:
                data["position_count"] = int(match.group(1))
                if index + 1 < len(rest):
                    candidate = rest[index + 1].strip()
                    if candidate.lower() not in {"planet", "aktionen"} and "planetentyp" not in candidate.lower():
                        if data["center"] and candidate.lower() not in data["center"].lower():
                            data["center"] = f"{data['center']} · {candidate}"
                        elif not data["center"]:
                            data["center"] = candidate
            lower = line.lower()
            if lower == "aktionen" or (lower.endswith("aktionen") and "planetentyp" in lower):
                table_start = index + 1
                break
        if table_start is None:
            warnings.append("Planetentabelle nicht gefunden.")
            result.records.append(ParsedRecord(kind="galaxy_system", label=label, data=data, warnings=warnings))
            return result

        data["planets"] = self._read_rows(rest[table_start:], data["position_count"], warnings)
        if data["position_count"] and len(data["planets"]) != data["position_count"]:
            warnings.append(
                f"{len(data['planets'])} von {data['position_count']} Positionen gefunden; "
                "die Kopie ist wohl unvollständig."
            )
        owned = sum(1 for planet in data["planets"] if planet["owner"])
        result.records.append(
            ParsedRecord(
                kind="galaxy_system",
                label=f"{label} ({owned} besiedelt)",
                data=data,
                warnings=warnings,
            )
        )
        return result

    @staticmethod
    def _read_rows(lines: list[str], count: int | None, warnings: list[str]) -> list[dict]:
        planets = []
        expected = 1
        index = 0
        limit = count or 99
        while index < len(lines) and expected <= limit:
            line = lines[index]
            if line.lower() in LEGEND:
                break
            if line != str(expected):
                index += 1  # action links and the like
                continue
            # the position cell may carry the number of own ships stationed there ("8" then "1")
            skip = 1
            while index + skip < len(lines) and SHIPS_RE.match(lines[index + skip]):
                skip += 1
            joined = _joined_row(lines, index + skip, expected, warnings)
            if joined is not None:
                planet, used = joined
                planets.append(planet)
                index += skip + used
                expected += 1
                continue
            cells = lines[index + skip : index + skip + 8]
            if len(cells) < 4:
                warnings.append(f"Position {expected} unvollständig.")
                break
            planet_type, object_type, owner = cells[0], cells[1], cells[2]
            pos = 3
            tag = ""
            rank = None
            if pos < len(cells) and (TAG_RE.match(cells[pos]) or cells[pos] in DASHES):
                tag_match = TAG_RE.match(cells[pos])
                tag = tag_match.group(1) if tag_match else ""
                pos += 1
                rank_match = RANK_RE.match(cells[pos]) if pos < len(cells) else None
                if rank_match:
                    rank = rank_match.group(1).lower()
                    pos += 1
            planet_name = _cell(cells[pos]) if pos < len(cells) else ""
            pos += 1
            points = None
            if pos < len(cells) and (cells[pos] in DASHES or re.fullmatch(r"[\d.,]+", cells[pos])):
                points = parse_int(cells[pos]) if cells[pos] not in DASHES else None
                pos += 1
            is_free = owner.lower() == FREE or owner in DASHES
            planets.append(
                {
                    "position": expected,
                    "planet_type": _cell(planet_type),
                    "object_type": _cell(object_type),
                    "owner": "" if is_free else owner,
                    "alliance_tag": "" if is_free else tag,
                    # None: the page shows no rank, so the stored one stays
                    "alliance_rank": rank if rank in {"hp", "hc"} and not is_free and tag else None,
                    "planet_name": "" if is_free else planet_name,
                    "points": None if is_free else points,
                }
            )
            index += skip + pos
            expected += 1
        return planets


def _split_planet_type(line: str) -> tuple[str, str] | None:
    """ "GesteinsplanetKolonie" -> ("Gesteinsplanet", "Kolonie"); None if the line is one plain cell."""
    for planet_type in PLANET_TYPES:
        if line.lower().startswith(planet_type.lower()) and len(line) > len(planet_type):
            if line[len(planet_type)].isspace():
                return None  # "Gesteinsplanet roter Nebel": one cell
            return line[: len(planet_type)], line[len(planet_type) :]
    for index, char in enumerate(line):
        if char in DASH_CHARS and index > 0:
            return line[:index], line[index:]
    return None


def _joined_row(lines: list[str], start: int, position: int, warnings: list[str]) -> tuple[dict, int] | None:
    """One position in the glued layout (see module docstring); (planet, lines used) or None."""
    if start >= len(lines):
        return None
    split = _split_planet_type(lines[start])
    if split is None:
        return None
    planet_type, rest = split
    object_type = ""
    if rest[:1] in DASH_CHARS:
        rest = rest[1:]
    else:
        object_type, rest = rest, ""
    planet = {
        "position": position,
        "planet_type": _cell(planet_type),
        "object_type": _cell(object_type),
        "owner": "",
        "alliance_tag": "",
        "alliance_rank": None,
        "planet_name": "",
        "points": None,
    }
    if rest and (FREE in rest.lower() or not rest.strip(DASH_CHARS)):
        return planet, 1  # free position: "Gesteinsplanet—Unbesetzt———", "Nichts—————"
    if not rest and start + 1 >= len(lines):
        return planet, 1
    index = start + 1
    owner = lines[index]
    if owner.lower() == FREE or owner in DASHES:
        return planet, 2
    planet["owner"] = owner
    index += 1
    if index < len(lines) and TAG_RE.match(lines[index]):
        planet["alliance_tag"] = TAG_RE.match(lines[index]).group(1)
        index += 1
    elif index < len(lines) and lines[index] in DASHES:
        index += 1
    tail = lines[index] if index < len(lines) else ""
    index += 1
    if tail[:1] in DASH_CHARS and not planet["alliance_tag"]:
        tail = tail[1:]  # empty tag cell glued to the next one
    rank_match = LEADING_RANK_RE.match(tail)
    if rank_match:
        rank = rank_match.group(1).lower()
        if rank in {"hp", "hc"} and planet["alliance_tag"]:
            planet["alliance_rank"] = rank
        tail = tail[rank_match.end() :]
    name = tail
    points_match = TRAILING_POINTS_RE.search(tail)
    if tail.endswith(tuple(DASH_CHARS)):
        name = tail[:-1]
    elif points_match:
        name = tail[: points_match.start()]
        planet["points"] = parse_int(points_match.group(1))
        if name[-1:].isdigit() or name[-1:].isspace():
            warnings.append(f"Position {position}: Planetenname und Punkte nicht sicher getrennt („{tail}“).")
    planet["planet_name"] = "" if name.strip() in DASHES else name.strip()
    return planet, index - start
