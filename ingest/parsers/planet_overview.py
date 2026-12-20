"""Planet overview parser.

Supports full table lines and vertical multi-line blocks; skips planets that already have a scan.
"""

from __future__ import annotations

import re

from scans.models import Planet

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_coords, parse_float, parse_int

COORDS_ONLY_RE = re.compile(r"^\d+:\d+:\d+$")
HEADER_RE = re.compile(r"^Koords\s+Planetentyp\s+Objekttyp\s+Spieler\s+Name\b", re.IGNORECASE)
ROW_RE = re.compile(r"^(?P<coords>\d+:\d+:\d+)\s+(?P<rest>.+)$")

STATS_RE = re.compile(
    r"(?P<fe>\d+)\s*%\s+"
    r"(?P<chem>\d+)\s*%\s+"
    r"(?P<ice>\d+)\s*%\s+"
    r"(?:(?P<ice_amt>\d[\d.,]*\s*[Mk]?)\s+)?"
    r"(?P<life>\d+)\s*%\s*"
    r"(?:(?P<grav>\d+[.,]\d+)\s*)?"
    r"(?P<specials>.*)$"
)

PLAYER_RE = re.compile(
    r"^(?P<obj>Heimatplanet|Kolonie|Außenposten|Basis)\s+"
    r"(?P<player>\S+)\s+"
    r"(?:(?P<alliance>[A-Za-z0-9_-]{1,12})\s+)?"
    r"(?P<pname>.+?)\s+"
    r"(?P<points>\d+)\s+"
    r"(?P<tail>\d+\s*%.*)$"
)
PLAYER_NO_POINTS_RE = re.compile(
    r"^(?P<obj>Heimatplanet|Kolonie|Außenposten|Basis)\s+"
    r"(?P<player>\S+)\s+"
    r"(?:(?P<alliance>[A-Za-z0-9_-]{1,12})\s+)?"
    r"(?P<pname>.+?)\s+"
    r"(?P<tail>100\s*%\s+100\s*%\s+100\s*%.*)$"
)
NEBULA_ONLY_RE = re.compile(
    r"^(?P<ptype>Gesteinsplanet|Eisplanet|Gasriese|Asteroidenfeld|Nichts|Ionensturm|Elektrosturm"
    r"|Gravitative Anomalie|Raumverzerrung)"
    r"(?:\s+(?P<nebula>(?:roter|gelber|grüner|blauer|violetter|voletter)\s+Nebel))?$",
    re.IGNORECASE,
)


def _parse_ice_amount(raw: str | None) -> int | None:
    if not raw:
        return None
    text = raw.strip().replace(" ", "")
    mult = 1
    if text.endswith(("M", "m")):
        mult = 1_000_000
        text = text[:-1]
    elif text.endswith(("k", "K")):
        mult = 1_000
        text = text[:-1]
    text = text.replace(".", "")
    val = parse_float(text)
    return round(val * mult) if val is not None else None


def _split_specials(raw: str) -> list[str]:
    text = (raw or "").strip()
    if not text:
        return []
    text = re.sub(r"\bvoletter\s+Nebel\b", "violetter Nebel", text, flags=re.IGNORECASE)
    parts = [p.strip(" ,") for p in text.split(",") if p.strip(" ,")]
    return [p for p in parts if p.lower() != "startplanet"]


def _has_existing_scan(galaxy: int, system: int, position: int) -> bool:
    planet = Planet.objects.filter(galaxy=galaxy, system=system, position=position).first()
    if planet is None:
        return False
    if getattr(planet, "latest_geoscan_id", None) is not None:
        return True
    if hasattr(planet, "geoscans") and planet.geoscans.exists():
        return True
    return False


@register
class PlanetOverviewParser(Parser):
    key = "planet_overview"
    label = "Galaxie-Planetenübersicht (PDF/Block)"
    version = 7

    def recognize(self, text: str) -> float:
        lines = clean_lines(text)
        if not lines:
            return 0.0
        if HEADER_RE.search(text) or ("Planetenübersicht" in text and "Planetentyp" in text and "Gravi" in text):
            return 0.95
        if any(COORDS_ONLY_RE.match(line) for line in lines) and any(
            line in {"Gesteinsplanet", "Eisplanet", "Gasriese", "Asteroidenfeld"} for line in lines
        ):
            return 0.85
        return 0.0

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        result = ParseResult()
        systems: dict[tuple[int, int], list[dict]] = {}
        skipped_existing: list[str] = []

        merged_lines: list[str] = []
        i = 0
        while i < len(lines):
            line = lines[i]
            if COORDS_ONLY_RE.match(line):
                chunk = [line]
                i += 1
                while i < len(lines) and not COORDS_ONLY_RE.match(lines[i]) and not ROW_RE.match(lines[i]):
                    chunk.append(lines[i])
                    i += 1
                merged_lines.append(" ".join(chunk))
            else:
                merged_lines.append(line)
                i += 1

        for line in merged_lines:
            if line.startswith("### Page ") and "###" in line[9:]:
                line = line.split("###", 2)[2].strip()
            if HEADER_RE.match(line) or line.startswith("IceUniverse.de"):
                continue

            m = ROW_RE.match(line)
            if not m:
                continue
            coords = parse_coords(m.group("coords"))
            if coords is None:
                continue
            galaxy, system, position = coords
            rest = m.group("rest").strip()

            # Bereits gescannte Planeten komplett überspringen
            if _has_existing_scan(galaxy, system, position):
                skipped_existing.append(f"{galaxy}:{system}:{position}")
                continue

            planet_type = ""
            owner = ""
            alliance = ""
            planet_name = ""
            points = None
            is_homeworld = False
            stats_tail = ""

            after_ptype = rest.split(" ", 1)[1] if " " in rest else ""
            pm = PLAYER_RE.match(after_ptype)
            pnm = PLAYER_NO_POINTS_RE.match(after_ptype) if not pm else None
            if pm or pnm:
                planet_type = rest.split(" ", 1)[0]
                match_obj = pm or pnm
                is_homeworld = match_obj.group("obj").lower() == "heimatplanet"
                owner = match_obj.group("player").strip()
                alliance = (match_obj.group("alliance") or "").strip()
                planet_name = match_obj.group("pname").strip()
                if pm:
                    points = parse_int(pm.group("points"))
                stats_tail = match_obj.group("tail").strip()
            else:
                nm = NEBULA_ONLY_RE.match(rest)
                if nm:
                    planet_type = nm.group("ptype")
                    neb = nm.group("nebula")
                    if neb:
                        stats_tail = f"0% 0% 0% 0% {neb}"
                else:
                    parts = rest.split(" ", 1)
                    planet_type = parts[0]
                    if planet_type == "Gravitative" and len(parts) > 1 and parts[1].startswith("Anomalie"):
                        planet_type = "Gravitative Anomalie"
                        stats_tail = parts[1][len("Anomalie") :].strip()
                    else:
                        stats_tail = parts[1].strip() if len(parts) > 1 else ""

            systems.setdefault((galaxy, system), []).append(
                {
                    "position": position,
                    "planet_type": planet_type,
                    "planet_name": planet_name,
                    "owner": owner,
                    "alliance": alliance,
                    "points": points,
                    "is_homeworld": is_homeworld,
                    "has_moon": "mond" in stats_tail.lower(),
                }
            )

            sm = STATS_RE.search(stats_tail)
            if sm:
                fe = parse_int(sm.group("fe")) or 0
                chem = parse_int(sm.group("chem")) or 0
                ice = parse_int(sm.group("ice")) or 0
                ice_amount = _parse_ice_amount(sm.group("ice_amt"))
                life = parse_int(sm.group("life")) or 0
                grav = parse_float(sm.group("grav")) if sm.group("grav") else None
                specials_list = _split_specials(sm.group("specials"))
                if grav is None and is_homeworld:
                    grav = 1.0
                has_moon = any(s.lower() == "mond" for s in specials_list)
                specials_list = [s for s in specials_list if s.lower() != "mond"]
                specials_str = ", ".join(specials_list) if specials_list else "Keine weiteren besonderen Eigenschaften."

                if any(v > 0 for v in (fe, chem, ice, life)) or grav is not None or specials_list:
                    geo_data = {
                        "galaxy": galaxy,
                        "system": system,
                        "position": position,
                        "planet_type": planet_type,
                        "planet_name": planet_name,
                        "iron_density": fe,
                        "chem_density": chem,
                        "ice_density": ice,
                        "ice_amount": ice_amount,
                        "life_conditions": life,
                        "gravity": grav,
                        "has_moon": has_moon,
                        "specials": specials_str,
                    }
                    result.records.append(
                        ParsedRecord(
                            kind="geo_scan",
                            label=f"Geo-Scan {galaxy}:{system}:{position}",
                            data=geo_data,
                        )
                    )

        for (galaxy, system), planets in sorted(systems.items()):
            result.records.append(
                ParsedRecord(
                    kind="system_view",
                    label=f"System {galaxy}:{system}",
                    data={"galaxy": galaxy, "system": system, "planets": planets},
                )
            )

        if skipped_existing:
            result.warnings.append(
                f"Bereits gescannte Planeten übersprungen ({len(skipped_existing)}): {', '.join(skipped_existing[:20])}"
            )
        if not result.records and not skipped_existing:
            result.warnings.append("Keine Planetenzeilen in der Übersicht gefunden.")
        return result
