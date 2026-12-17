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

    if parser.key == "building_info" and paste.submitted_by is not None:
        from accounts.models import AuditEvent

        vision_bonus = sum(
            int((r.data.get("attributes") or {}).get("vision_total", 0))
            for r in parsed.records
            if r.kind == "tech_item"
        )
        active_coords = None
        if sidebar is not None:
            g, s, p = sidebar.data.get("galaxy"), sidebar.data.get("system"), sidebar.data.get("position")
            if all(isinstance(v, int) for v in (g, s, p)):
                active_coords = (g, s, p)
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
