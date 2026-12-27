from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone

import logistics.handlers  # noqa: F401
from core.models import Round
from economy.handlers import _resolve_coords

from .handlers import STATUS_LABELS, Outcome, get_handler
from .models import Paste, normalize_text, text_hash
from .parsers.base import detect, get_parser
from .parsers.building_info import BuildingInfoParser
from .parsers.planet_status import status_record
from .parsers.util import parse_coords

log = logging.getLogger(__name__)

BASE_VISIBILITY_RADIUS = 5


@dataclass
class SubmitResult:
    paste: Paste
    already_known: bool = False
    counts: dict[str, int] = field(default_factory=dict)
    source: str = ""


def _format_visibility_from_planets(planet_radii: dict[tuple[int, int, int], int]) -> str:
    by_gal: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for (gal, sys, _pos), radius in planet_radii.items():
        by_gal[gal].append((max(1, sys - radius), sys + radius))
    parts = []
    for gal in sorted(by_gal):
        intervals = sorted(by_gal[gal])
        merged: list[list[int]] = []
        for low, high in intervals:
            if not merged or low > merged[-1][1] + 1:
                merged.append([low, high])
            else:
                merged[-1][1] = max(merged[-1][1], high)
        for low, high in merged:
            parts.append(f"{gal}:{low} bis {gal}:{high}")
    return ", ".join(parts)


def recalculate_user_visibility(
    user,
    active_planet_coords: tuple[int, int, int] | None = None,
    active_bonus: int | None = None,
) -> str:
    """Recalculate a user's visibility range from their own planets (base ±5) + vision buildings."""
    from accounts.models import AuditEvent
    from economy.models import PlanetStatus

    bonus_by_coords: dict[tuple[int, int, int], int] = {}
    for ev in AuditEvent.objects.filter(user=user, action="planet.vision_bonus").order_by("pk"):
        coords = parse_coords((ev.data or {}).get("coords", ""))
        if coords:
            try:
                bonus_by_coords[coords] = int((ev.data or {}).get("bonus", 0))
            except (TypeError, ValueError):
                pass
    if active_planet_coords is not None and active_bonus is not None:
        bonus_by_coords[active_planet_coords] = active_bonus

    known_planets: set[tuple[int, int, int]] = set()
    home = parse_coords(user.home_planet)
    if home:
        known_planets.add(home)
    for ps in PlanetStatus.objects.filter(user=user, is_latest=True):
        known_planets.add((ps.galaxy, ps.system, ps.position))
    if active_planet_coords is not None:
        known_planets.add(active_planet_coords)

    radii = {coords: BASE_VISIBILITY_RADIUS + bonus_by_coords.get(coords, 0) for coords in known_planets}
    computed = _format_visibility_from_planets(radii)
    if user.auto_visibility_range != computed:
        user.auto_visibility_range = computed
        user.save(update_fields=["auto_visibility_range"])
    return computed


def submit(text: str, user, source: str = "") -> SubmitResult:
    """Store and parse a new text. An identical text is not stored twice unless its scans were deleted."""
    normalized = normalize_text(text)
    current_round = Round.active().number
    # the same text in a new round is a new paste (the round started anew)
    existing = Paste.objects.filter(sha256=text_hash(normalized), round=current_round).order_by("pk").first()
    if existing is not None:
        has_scans = hasattr(existing, "geoscans") and existing.geoscans.exists()
        was_missing_handler = any("Kein Handler" in (entry.get("message") or "") for entry in (existing.result or []))
        if was_missing_handler:
            process(existing)
            return SubmitResult(paste=existing, counts=_count(existing.result), source=source)
        if not has_scans and "geo" in (existing.parser_key or ""):
            existing.delete()
        else:
            if user is not None:
                if existing.parser_key == "building_info" or "Sichtweite" in normalized:
                    process(existing)
                else:
                    recalculate_user_visibility(user)
            return SubmitResult(paste=existing, already_known=True, counts=_count(existing.result), source=source)
    paste = Paste.objects.create(
        raw_text=normalized, submitted_by=user, source=(source or "")[:100], round=current_round
    )
    process(paste)
    return SubmitResult(paste=paste, counts=_count(paste.result), source=source)


def process(paste: Paste, parser_key: str | None = None) -> Paste:
    """Parse a text (again). Also used by ``reparse`` after parser changes."""
    parser = get_parser(parser_key) if parser_key else detect(paste.raw_text)
    paste.processed_at = timezone.now()
    if parser is None:
        paste.parser_key, paste.parser_version = "", 0
        paste.status = Paste.Status.UNRECOGNIZED
        paste.message = "Text nicht erkannt. Ein Admin kann ihn später erneut auswerten."
        paste.record_count, paste.result = 0, []
        paste.save()
        return paste

    paste.parser_key, paste.parser_version = parser.key, parser.version
    try:
        parsed = parser.parse(paste.raw_text)
    except Exception as exc:
        log.exception("Parser %s fehlgeschlagen für Paste %s", parser.key, paste.pk)
        paste.status, paste.message = Paste.Status.ERROR, f"Parserfehler: {exc}"[:500]
        paste.record_count, paste.result = 0, []
        paste.save()
        return paste

    records = list(parsed.records)
    main_count = len(records)
    sidebar = None
    if parser.key != "planet_status":
        sidebar = status_record(paste.raw_text)
        if sidebar is not None:
            records.append(sidebar)

    results = []
    errors = 0
    planet_updated = False
    for record in records:
        handler = get_handler(record.kind)
        if handler is None:
            outcome = Outcome("skipped", f"Kein Handler für {record.kind}")
        else:
            try:
                with transaction.atomic():
                    outcome = handler(record, paste)
            except Exception as exc:
                log.exception("Handler %s fehlgeschlagen", record.kind)
                outcome = Outcome("error", str(exc)[:200])
        if outcome.status == "error":
            errors += 1
        if record.kind == "planet_status" and outcome.status in ("created", "updated"):
            planet_updated = True
        results.append(
            {
                "label": record.label,
                "status": outcome.status,
                "status_label": STATUS_LABELS.get(outcome.status, outcome.status),
                "message": outcome.message,
                "warnings": record.warnings,
                "url": outcome.url,
            }
        )

    if paste.submitted_by is not None:
        if parser.key == "building_info" or "Sichtweite" in paste.raw_text:
            from accounts.models import AuditEvent

            building_records = (
                parsed.records if parser.key == "building_info" else BuildingInfoParser().parse(paste.raw_text).records
            )
            vision_bonus = sum(
                int((r.data.get("attributes") or {}).get("vision_total", 0))
                for r in building_records
                if r.kind == "tech_item"
            )
            active_coords = None
            if sidebar is not None:
                active_coords = _resolve_coords(paste.submitted_by, sidebar.data)
            if active_coords is None and parser.key == "planet_status" and parsed.records:
                active_coords = _resolve_coords(paste.submitted_by, parsed.records[0].data)
            if active_coords is None:
                active_coords = parse_coords(paste.submitted_by.home_planet)
            if active_coords is not None:
                coords_str = f"{active_coords[0]}:{active_coords[1]}:{active_coords[2]}"
                AuditEvent.log(
                    None,
                    "planet.vision_bonus",
                    f"Sichtweite-Bonus {coords_str}: +{vision_bonus}",
                    data={"coords": coords_str, "bonus": vision_bonus},
                    user=paste.submitted_by,
                )
            recalculate_user_visibility(paste.submitted_by, active_coords, vision_bonus)
        elif planet_updated:
            recalculate_user_visibility(paste.submitted_by)

    paste.result = results
    paste.record_count = len(results)
    if not main_count:
        paste.status = Paste.Status.PARTIAL
        paste.message = " ".join(parsed.warnings) or "Erkannt, aber keine Datensätze gefunden."
    elif errors:
        paste.status = Paste.Status.PARTIAL if errors < len(results) else Paste.Status.ERROR
        paste.message = f"{errors} von {len(results)} Datensätzen fehlerhaft."
    else:
        paste.status = Paste.Status.OK
        paste.message = " ".join(parsed.warnings)[:500]
    paste.save()
    return paste


def _count(result: list) -> dict[str, int]:
    counts: dict[str, int] = {}
    for entry in result or []:
        label = entry.get("status_label", entry.get("status"))
        counts[label] = counts.get(label, 0) + 1
    return counts
