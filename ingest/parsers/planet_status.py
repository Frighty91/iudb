"""Planet status in the sidebar of almost every game page ("PLANETENSTATUS")."""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_coords, parse_float, parse_int

RATE_RE = re.compile(r"^(?P<head>.*?)\((?P<rate>[^()]*)/h\)$")
RATE_ONLY_RE = re.compile(r"^\((?P<rate>[^()]*)/h\)$")
PERCENT_TAIL_RE = re.compile(r"\d[\d.,]*\s*%.*$")
STORE_ITEM_RE = re.compile(
    # "VV4A 0": a name may contain digits after its first letter
    r"[^A-Za-zÄÖÜäöüß\d∞]*(?P<name>[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß\d]*(?:/[A-Za-zÄÖÜäöüß]+)?)\s+(?P<value>∞|[\d.,]+)"
)
POPULATION_RE = re.compile(
    r"(?:Frei:\s*)?([\d.,]+)\s*/\s*(?:Gesamt:\s*)?([\d.,]+)\s*/\s*(?:Maximal:\s*)?([\d.,]+)",
    re.IGNORECASE,
)
PERCENT_RE = re.compile(r"([\d.,]+)\s*%")
RESEARCH_PROGRESS_RE = re.compile(r"^([\d.,]+)\s*/\s*([\d.,]+)\s*FP$")
# copies whose sidebar lines run together (PC, 2026-12-29): "⛓️ Eisen(+978/h)29720", "😊 Zufriedenheit(+0,04/h)86,81 %",
# "🔬 Forschungspunkte737,1 FP/h", "🧪 exterrestrisches Siedeln8.253,8 / 25.000 FP", "LAGER🧪 Chemie 10.000…"
INLINE_RATE_RE = re.compile(r"^(?P<head>.*?)\((?P<rate>[^()]*)/h\)(?P<value>-?\d[\d.,]*(?:\s*%)?)$")
INLINE_FP_RE = re.compile(r"^[^A-Za-zÄÖÜäöüß]*Forschungspunkte\s*(?P<fp>[\d.,]+)\s*FP/h$")
INLINE_RESEARCH_RE = re.compile(r"^(?P<name>.*?[A-Za-zÄÖÜäöüß)])(?P<done>\d[\d.,]*)\s*/\s*(?P<total>[\d.,]+)\s*FP$")
OWN_PLANETS_RE = re.compile(r"^(\d+)\s+eigene\s+Planeten$", re.IGNORECASE)
ECONOMY_PAGE_RE = re.compile(r"^Wirtschaftsübersicht von (.+)$")
RUN_TOGETHER_PLANET_RE = re.compile(r"^[^A-Za-zÄÖÜäöüß]*(Heimatwelt|Kolonie|Mond|Außenposten)([^▦]+)▦")
# since 2026-12-29: "3-97-5 Moep (Heimatwelt)" under AKTIVER PLANET (coordinates with dashes, type in brackets)
DASH_PLANET_RE = re.compile(r"^(\d+)-(\d+)-(\d+)\s+(.+?)(?:\s+\(([^()]*)\))?$")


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


def _sidebar_name(lines: list[str], active: int | None, data: dict) -> None:
    """Count of own planets and type/name of the active planet from the sidebar."""
    if active is None:
        return
    # the count follows right after the heading; since 2026-12-29 after the list of the own planets
    after = 1 + len(_dash_planets(lines, active))
    own_match = OWN_PLANETS_RE.match(lines[active + after]) if active + after < len(lines) else None
    if own_match:
        data["own_planet_count"] = int(own_match.group(1))
    hw = _index(lines, "Heimatwelt", active)
    if hw is not None and hw + 1 < len(lines) and hw - active <= after + 5:
        data["homeworld_name"] = lines[hw + 1].strip()[:100]
    # lines run together (PC, 2026-12-29): "◈HeimatweltMoep▦GebäudePlaneten ausbauen▥Wirtschaft…"
    for line in lines[active + 1 : active + 4]:
        joined = RUN_TOGETHER_PLANET_RE.match(line)
        if joined:
            kind, name = joined.group(1), joined.group(2).strip()[:100]
            if kind == "Heimatwelt":
                data.setdefault("homeworld_name", name)
            else:
                data["active_object_type"], data["active_planet_name"] = kind, name
            return
    # since 2026-12-21: "AKTIVER PLANET / 2 eigene Planeten / ◈ / Kolonie / Eisblume" (no coordinates)
    words = [
        (index, line)
        for index, line in enumerate(lines[active + after : active + after + 5], start=active + after)
        if re.search(r"[A-Za-zÄÖÜäöü]", line)
        and not OWN_PLANETS_RE.match(line)
        and not line.startswith("[")
        and not DASH_PLANET_RE.match(line)
    ]
    if len(words) >= 2 and words[1][0] == words[0][0] + 1 and "homeworld_name" not in data:
        data["active_object_type"] = words[0][1][:50]
        data["active_planet_name"] = words[1][1][:100]


def _dash_planets(lines: list[str], active: int) -> list[tuple[tuple[int, int, int], str, str]]:
    """The own planets listed under AKTIVER PLANET since 2026-12-29: "3-20-8 Knutschkugel (Heimatwelt)",
    "3-14-7 Flauschpuschel", … (all of them, not only the active one)."""
    found = []
    for line in lines[active + 1 : active + 40]:
        match = DASH_PLANET_RE.match(line.strip())
        if not match:
            break
        coords = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
        found.append((coords, match.group(4).strip()[:100], (match.group(5) or "").strip()[:50]))
    return found


def _detect_active_planet(lines: list[str], data: dict) -> None:
    """Find active planet coordinates & name across desktop and mobile layouts."""
    active = _index(lines, "AKTIVER PLANET")
    _sidebar_name(lines, active, data)
    if active is not None and active + 1 < len(lines):
        parsed = _extract_bracket_planet(lines[active + 1])
        if parsed:
            (data["galaxy"], data["system"], data["position"]), data["planet_name"] = parsed
            return
        # the list of the own planets: with one planet it is the active one; with several the active one is
        # the planet named below the list ("◈ / Kolonie / Flauschpuschel") or in PLANETENÜBERSICHT
        planets = _dash_planets(lines, active)
        name = (data.get("active_planet_name") or data.get("homeworld_name") or "").lower()
        hits = [p for p in planets if p[1].lower() == name] if len(planets) > 1 else planets
        if len(hits) == 1:
            (data["galaxy"], data["system"], data["position"]), data["planet_name"], kind = hits[0]
            if kind and "active_object_type" not in data:
                data["active_object_type"] = kind
            return

    overview = _index(lines, "PLANETENÜBERSICHT")
    if overview is not None:
        for offset in range(1, 5):
            if overview + offset < len(lines):
                parsed = _extract_bracket_planet(lines[overview + offset])
                if parsed:
                    (data["galaxy"], data["system"], data["position"]), data["planet_name"] = parsed
                    return

    # AUSBAUSTATUS and fleet movements list several planets; they never name the active one
    # (user, 2026-12-21). Without coordinates the handler resolves the name of the active planet.


def _coords_from_system_table(text: str, data: dict) -> None:
    """Active planet known only by name: take its coordinates from a system table in the same text."""
    name = (data.get("active_planet_name") or "").lower()
    if not name or "galaxy" in data:
        return
    from .galaxy import SolarSystemParser  # same package, pure

    for record in SolarSystemParser().parse(text).records:
        matches = [planet for planet in record.data.get("planets", []) if planet["planet_name"].lower() == name]
        typed = [planet for planet in matches if planet["object_type"] == data.get("active_object_type")]
        found = typed or matches
        if len(found) == 1:
            data["galaxy"], data["system"] = record.data["galaxy"], record.data["system"]
            data["position"] = found[0]["position"]
            data["planet_name"] = data["active_planet_name"]
            return


def _store_resource(
    data: dict, name: str, rate: float | None, value_line: str, extra_line: str, percent_val: float | None
) -> None:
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
    # the economy page names its planet ("Wirtschaftsübersicht von Moep"), also in phone copies without sidebar
    if "galaxy" not in data and not data.get("active_planet_name") and not data.get("homeworld_name"):
        economy = next((ECONOMY_PAGE_RE.match(line) for line in lines if ECONOMY_PAGE_RE.match(line)), None)
        if economy:
            data["active_planet_name"] = economy.group(1).strip()[:100]
    _coords_from_system_table(text, data)

    storage_at = _index(lines, "LAGER", start)
    inline_storage = None
    if storage_at is None:
        inline_storage = next(
            (i for i in range(start + 1, min(len(lines), start + 60)) if lines[i].startswith("LAGER")), None
        )
    end = (
        storage_at
        if storage_at is not None
        else inline_storage
        if inline_storage is not None
        else min(len(lines), start + 60)
    )
    index = start + 1
    while index < end:
        line = lines[index]
        following = lines[index + 1] if index + 1 < len(lines) else ""
        fp_inline = INLINE_FP_RE.match(line)
        if fp_inline:
            data["fp_per_hour"] = _number(fp_inline.group("fp"))
            research = INLINE_RESEARCH_RE.match(following) if index + 1 < end else None
            if research:
                data["research"] = {
                    "name": re.sub(r"^[^A-Za-zÄÖÜäöüß0-9]+", "", research.group("name")).strip(),
                    "fp_done": _number(research.group("done")),
                    "fp_total": _number(research.group("total")),
                }
                index += 1
            index += 1
            continue
        inline = INLINE_RATE_RE.match(line)
        if inline and inline.group("head").strip():
            head = re.sub(r"^[^A-Za-zÄÖÜäöüß]+", "", inline.group("head"))
            percent = PERCENT_RE.search(head)
            name = PERCENT_TAIL_RE.sub("", head).strip()
            if name:
                _store_resource(
                    data,
                    name,
                    _number(inline.group("rate")),
                    inline.group("value"),
                    following,
                    _number(percent.group(1)) if percent else None,
                )
                index += 1
                continue
        if line.endswith("Forschungspunkte"):
            data["fp_per_hour"] = _number(following)
            index += 2
            # the research running now: "🧪 Robotik" and "4.572,9 / 30.000 FP"
            name = lines[index] if index < end else ""
            progress = RESEARCH_PROGRESS_RE.match(lines[index + 1]) if index + 1 < end else None
            if name and progress:
                data["research"] = {
                    "name": re.sub(r"^[^A-Za-zÄÖÜäöüß0-9]+", "", name).strip(),
                    "fp_done": _number(progress.group(1)),
                    "fp_total": _number(progress.group(2)),
                }
                index += 2
            continue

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

    if storage_at is None and inline_storage is not None:
        for line in lines[inline_storage : inline_storage + 2]:
            for label, target in (("LAGER", data["storage"]), ("BUNKER", data["bunker"])):
                if line.startswith(label):
                    for match in STORE_ITEM_RE.finditer(line[len(label) :]):
                        value = match.group("value")
                        target[match.group("name").strip()] = None if value == "∞" else parse_int(value)
    if storage_at is not None:
        target = data["storage"]
        for line in lines[storage_at + 1 : storage_at + 30]:
            if line == "BUNKER":
                target = data["bunker"]
                continue
            matches = list(STORE_ITEM_RE.finditer(line))
            if not matches:
                break
            for match in matches:
                value = match.group("value")
                target[match.group("name").strip()] = None if value == "∞" else parse_int(value)
    if not data["resources"]:
        return None
    return data


def status_record(text: str) -> ParsedRecord | None:
    data = parse_status(text)
    if data is None:
        return None
    if "galaxy" in data:
        coords = f"{data['galaxy']}:{data['system']}:{data['position']}"
    else:
        coords = data.get("homeworld_name") or data.get("active_planet_name") or "?"
    return ParsedRecord(kind="planet_status", label=f"Planetenstatus {coords}", data=data)


@register
class PlanetStatusParser(Parser):
    key = "planet_status"
    label = "Planetenstatus"
    version = 8

    def recognize(self, text: str) -> float:
        return 0.05 if "PLANETENSTATUS" in text and parse_status(text) else 0.0

    def parse(self, text: str) -> ParseResult:
        record = status_record(text)
        return ParseResult(records=[record] if record else [])


QUEUE_PLANET_RE = re.compile(r"^(\d+)-(\d+)-(\d+)\s*·\s*(.+)$")
QUEUE_ENTRY_RE = re.compile(
    r"Bauplatz\s*(?P<slot>\d+)\s*(?P<name>.+?)\s*(?P<status>Im Bau|Warteschlange)\s*"
    r"Fertig um\s*(?P<day>\d{1,2})\.(?P<month>\d{1,2})\.(?P<year>\d{4})?,?\s*"
    r"(?P<hour>\d{1,2}):(?P<minute>\d{2})\s*Uhr\s*"
    # more than a day left: "1 T 02:35:58" (user, 2026-12-30)
    r"(?:(?P<days>\d+)\s*T(?:ag|age)?\.?\s*)?"
    r"(?P<h>\d+):(?P<m>\d{2}):(?P<s>\d{2})",
    re.IGNORECASE,
)
RESEARCH_FINISH_RE = re.compile(
    r"Voraussichtliche Fertigstellung:\s*(\d{1,2})\.(\d{1,2})\.(\d{4}),?\s*(\d{1,2}):(\d{2})(?::(\d{2}))?"
)


def parse_build_status(text: str) -> dict[tuple[int, int, int], list[dict]]:
    """The "AUSBAUSTATUS" block of the home page: per planet (galaxy, system, position) its queue as
    ``{slot, status, name, remaining_seconds, finish}`` with ``finish`` = (day, month, year, hour,
    minute); year is None when the game shows none. Works with glued cells ("Bauplatz 1kleines
    ForschungslaborIm BauFertig um 23.12., 09:55 Uhr02:44:05") and with one cell per line.
    Not part of ``parse()``; the start planner reads it from the stored paste."""
    lines = clean_lines(text)
    start = _index(lines, "AUSBAUSTATUS")
    if start is None:
        return {}
    queues: dict[tuple[int, int, int], list[dict]] = {}
    planet, chunk = None, []

    def flush():
        if planet is None:
            return
        for match in QUEUE_ENTRY_RE.finditer(" ".join(chunk)):
            year = match.group("year")
            queues.setdefault(planet, []).append(
                {
                    "slot": int(match.group("slot")),
                    "status": match.group("status"),
                    "name": match.group("name").strip(),
                    "remaining_seconds": int(match.group("days") or 0) * 86400
                    + int(match.group("h")) * 3600
                    + int(match.group("m")) * 60
                    + int(match.group("s")),
                    "finish": (
                        int(match.group("day")),
                        int(match.group("month")),
                        int(year) if year else None,
                        int(match.group("hour")),
                        int(match.group("minute")),
                    ),
                }
            )

    for line in lines[start + 1 :]:
        if line.upper() in ("SCHIFFSBAU", "FORSCHUNGSSTATUS", "PLANETENÜBERSICHT"):
            break
        header = QUEUE_PLANET_RE.match(line)
        if header:
            flush()
            planet, chunk = (int(header.group(1)), int(header.group(2)), int(header.group(3))), []
            continue
        chunk.append(line)
    flush()
    return queues


def parse_research_status(text: str) -> dict | None:
    """The "FORSCHUNGSSTATUS" block of the home page: current research, FP done and total, FP/h and the
    expected finish ("Voraussichtliche Fertigstellung: 25.12.2026, 21:38:23") as (year, month, day,
    hour, minute, second). Not part of ``parse()``."""
    lines = clean_lines(text)
    start = _index(lines, "FORSCHUNGSSTATUS")
    if start is None:
        return None
    block = []
    for line in lines[start + 1 :]:
        if line.upper() in ("PLANETENÜBERSICHT", "SCHIFFSBESTAND"):
            break
        block.append(line)
    joined = "\n".join(block)
    name = re.search(r"Aktuelle Forschung\s*\n?\s*(.+)", joined)
    progress = re.search(r"([\d.,]+)\s*/\s*([\d.,]+)\s*FP", joined)
    rate = re.search(r"([\d.,]+)\s*FP/h", joined)
    finish = RESEARCH_FINISH_RE.search(joined)
    if not name:
        return None
    result = {"name": name.group(1).strip(), "fp_done": None, "fp_total": None, "fp_per_hour": None, "finish": None}
    if progress:
        result["fp_done"], result["fp_total"] = _number(progress.group(1)), _number(progress.group(2))
    if rate:
        result["fp_per_hour"] = _number(rate.group(1))
    if finish:
        year, month, day = int(finish.group(3)), int(finish.group(2)), int(finish.group(1))
        result["finish"] = (year, month, day, int(finish.group(4)), int(finish.group(5)), int(finish.group(6) or 0))
    return result
