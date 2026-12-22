"""Transport and ship transfer reports ("Nachrichten" → "Flottenberichte").

Both reports share one layout. They are two parsers so the paste list shows which kind it
was: ``transport_report`` for "Transportbericht", ``uebergabe_report`` for
"Schiffsübergabebericht". Both give ``transport`` records.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_coords, parse_datetime, parse_int

TITLE_RE = re.compile(r"^(?:Transportbericht|Schiffsübergabebericht):\s*(.+)$")
CARGO_RE = re.compile(r"^(?P<name>\D.*?)\s+(?P<delivered>[\d.,]+)\s+(?P<expired>[\d.,]+)(?:\s+(?P<returned>[\d.,]+))?$")
SHIP_RE = re.compile(r"^(?P<name>.+?)\s+(?P<count>[\d.,]+)\s+(?P<crew>[\d.,]+)$")
SECTION_HEADINGS = ("Transportierte Fracht", "Entladung am Zielplaneten", "Schiffe und Besatzung")
FIELDS = {
    "Mission": "mission",
    "Absender": "sender",
    "Empfänger": "receiver",
    "Startkoordinaten": "start",
    "Zielkoordinaten": "target",
}


@register
class TransportReportParser(Parser):
    key = "transport_report"
    label = "Transportbericht"
    version = 4
    title = "Transportbericht"

    def recognize(self, text: str) -> float:
        if re.search(rf"^\s*{self.title}:", text, re.MULTILINE) and (
            "Transportierte Fracht" in text or "Schiffe und Besatzung" in text
        ):
            return 0.9
        return 0.0

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        result = ParseResult()
        start = next((i for i, line in enumerate(lines) if TITLE_RE.match(line)), None)
        if start is None:
            return result
        is_ship_transfer = lines[start].startswith("Schiffsübergabebericht:")
        data: dict = {"sent_at": None, "status": "", "cargo": [], "ships": [], "is_ship_transfer": is_ship_transfer}
        warnings: list[str] = []
        index = start + 1
        if index < len(lines) and parse_datetime(lines[index]):
            data["sent_at"] = parse_datetime(lines[index])
            index += 1
        if index < len(lines) and lines[index] not in FIELDS:
            data["status"] = lines[index][:100]
            index += 1
        while index < len(lines) and lines[index] not in SECTION_HEADINGS:
            key = FIELDS.get(lines[index])
            if key and index + 1 < len(lines):
                data[key] = lines[index + 1][:100]
                index += 2
            else:
                index += 1

        if index < len(lines) and lines[index] in ("Transportierte Fracht", "Entladung am Zielplaneten"):
            index += 2  # skip section heading and table header
            while index < len(lines) and lines[index] != "Schiffe und Besatzung":
                match = CARGO_RE.match(lines[index])
                if not match:
                    break
                data["cargo"].append(
                    {
                        "resource": match.group("name").strip(),
                        "delivered": parse_int(match.group("delivered")) or 0,
                        "expired": parse_int(match.group("expired")) or 0,
                        "returned": parse_int(match.group("returned")) or 0,
                    }
                )
                index += 1

        if index < len(lines) and lines[index] == "Schiffe und Besatzung":
            index += 1
            while index < len(lines) and not lines[index].startswith("Schiffstyp"):
                index += 1
            index += 1  # skip table header
            while index < len(lines):
                match = SHIP_RE.match(lines[index])
                if not match:
                    break
                data["ships"].append(
                    {
                        "ship": match.group("name").strip(),
                        "count": parse_int(match.group("count")) or 0,
                    }
                )
                index += 1

        for key in ("start", "target"):
            coords = parse_coords(data.get(key, ""))
            data[key] = list(coords) if coords else None
        missing = [label for label, key in FIELDS.items() if key != "mission" and not data.get(key)]
        if data["sent_at"] is None:
            missing.append("Zeit")
        if missing:
            warnings.append("Nicht erkannt: " + ", ".join(missing))
            result.warnings.append("Bericht unvollständig: " + ", ".join(missing))
            return result
        if not data["cargo"] and not data["ships"]:
            warnings.append("Keine Fracht oder Schiffe gefunden.")

        who = f"{data['sender']} → {data['receiver']} ({data['sent_at']:%d.%m. %H:%M})"
        if is_ship_transfer:
            ship_data = {**data, "cargo": [], "is_ship_transfer": True}
            result.records.append(
                ParsedRecord(kind="transport", label=f"Schiffsübergabe {who}", data=ship_data, warnings=warnings)
            )
            if data["cargo"]:
                cargo_data = {**data, "ships": [], "is_ship_transfer": False}
                result.records.append(ParsedRecord(kind="transport", label=f"Transport {who}", data=cargo_data))
        else:
            result.records.append(
                ParsedRecord(kind="transport", label=f"Transport {who}", data=data, warnings=warnings)
            )
        return result


@register
class ShipTransferReportParser(TransportReportParser):
    """Ship transfer report ("Schiffsübergabebericht"): ships and the unloaded cargo (crew)."""

    key = "uebergabe_report"
    label = "Schiffsübergabebericht"
    version = 1
    title = "Schiffsübergabebericht"
