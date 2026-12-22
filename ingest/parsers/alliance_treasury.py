"""Alliance treasury page ("Allianzen" → "Allianzkasse").

Reads the "Transaktionshistorie": every booking is five lines

    Allianzsteuer | Einzahlung | Auszahlung
    <player>            (for a payout: "<admin> → <recipient>")
    22.12.26, 09:52
    +3,807261           (payouts carry a minus sign)
    Stand: 61.386,84444

The page only shows the latest 100 bookings of the whole alliance. "Meine
Steuerhistorie" above it lists every tax payment of the member who copied the page:

    21.12.26, 17:05
    Einkommenssteuer
    Bezahlt             (or "Keine Steuer fällig")
    27,084706 Credits
    Fällig: 27,084706 Credits

Those payments count for the page owner: the name from the PC sidebar
("<name> · Profil bearbeiten"), otherwise the member who pasted it. The handler keeps
every booking once and does not count a tax payment twice when it is in both lists.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_datetime

KINDS = {"Allianzsteuer": "tax", "Einzahlung": "deposit", "Auszahlung": "payout"}
AMOUNT_RE = re.compile(r"^(?P<sign>[+\-−–])\s*(?P<value>\d[\d.]*(?:,\d+)?)$")
BALANCE_RE = re.compile(r"^Stand:\s*(?P<value>-?\d[\d.]*(?:,\d+)?)$")
CURRENT_RE = re.compile(r"^(?P<value>\d[\d.]*(?:,\d+)?)\s*Credits$")
PROFILE_RE = re.compile(r"^(?P<name>\S.*?)\s*·\s*Profil bearbeiten$")
ARROW_RE = re.compile(r"\s*(?:→|->)\s*")


def parse_credits(text: str) -> Decimal | None:
    """German credit amounts: '61.386,84444' -> Decimal('61386.84444'), '10.000' -> 10000."""
    value = (text or "").strip().replace(".", "").replace(",", ".")
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


@register
class AllianceTreasuryParser(Parser):
    key = "alliance_treasury"
    label = "Allianzkasse"
    version = 2

    def recognize(self, text: str) -> float:
        if re.search(r"^\s*Transaktionshistorie\s*$", text, re.MULTILINE) and re.search(
            r"^\s*Allianzkasse\s*$", text, re.MULTILINE
        ):
            return 0.9
        return 0.0

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        result = ParseResult()
        try:
            start = lines.index("Transaktionshistorie")
        except ValueError:
            return result

        current = None
        owner = ""
        own_tax: list[dict] = []
        for index, line in enumerate(lines[:start]):
            if line == "Aktueller Kassenstand" and index + 1 < len(lines):
                match = CURRENT_RE.match(lines[index + 1])
                if match:
                    current = parse_credits(match.group("value"))
            match = PROFILE_RE.match(line)
            if match and not owner:
                owner = match.group("name")[:100]
        if "Meine Steuerhistorie" in lines[:start]:
            index = lines.index("Meine Steuerhistorie") + 1
            while index + 3 < start:
                booked_at = parse_datetime(lines[index])
                status, amount_line = lines[index + 2], lines[index + 3]
                match = CURRENT_RE.match(amount_line)
                if booked_at is None or match is None:
                    index += 1
                    continue
                amount = parse_credits(match.group("value"))
                if status == "Bezahlt" and amount:
                    own_tax.append({"booked_at": booked_at, "amount": str(amount)})
                index += 4

        entries: list[dict] = []
        warnings: list[str] = []
        index = start + 1
        while index < len(lines):
            kind = KINDS.get(lines[index])
            if kind is None or index + 3 >= len(lines):
                index += 1
                continue
            who, when, amount_line = lines[index + 1], lines[index + 2], lines[index + 3]
            booked_at = parse_datetime(when)
            amount_match = AMOUNT_RE.match(amount_line)
            if booked_at is None or amount_match is None:
                warnings.append(f"Buchung nicht lesbar: {lines[index]} {who} {when} {amount_line}"[:200])
                index += 1
                continue
            amount = parse_credits(amount_match.group("value"))
            balance = None
            step = 4
            if index + 4 < len(lines):
                balance_match = BALANCE_RE.match(lines[index + 4])
                if balance_match:
                    balance = parse_credits(balance_match.group("value"))
                    step = 5
            parts = [part.strip() for part in ARROW_RE.split(who) if part.strip()]
            if kind == "payout":
                actor = parts[0] if parts else ""
                recipient = parts[-1] if len(parts) > 1 else ""
                if not recipient:
                    warnings.append(f"Auszahlung ohne Empfänger: {who}"[:200])
            else:
                actor, recipient = (parts[0] if parts else ""), ""
            if not actor or amount is None:
                warnings.append(f"Buchung nicht lesbar: {lines[index]} {who}"[:200])
                index += step
                continue
            entries.append(
                {
                    "kind": kind,
                    "booked_at": booked_at,
                    "actor": actor[:100],
                    "recipient": recipient[:100],
                    "amount": str(amount),
                    "balance": None if balance is None else str(balance),
                }
            )
            index += step

        if not entries and not own_tax:
            result.warnings.append("Keine Buchungen in der Transaktionshistorie gefunden.")
            return result
        data = {
            "balance": None if current is None else str(current),
            "entries": entries,
            "owner": owner,
            "own_tax": own_tax,
        }
        newest = max(entry["booked_at"] for entry in entries + own_tax)
        label = (
            f"Allianzkasse: {len(entries)} Buchungen, {len(own_tax)} eigene Steuerzahlungen bis {newest:%d.%m. %H:%M}"
        )
        result.records.append(ParsedRecord(kind="alliance_treasury", label=label, data=data, warnings=warnings))
        return result
