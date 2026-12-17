from datetime import timedelta

from ingest.handlers import Outcome, handles
from techtree.models import Resource

from .models import PlanetStatus


def _resources(data: dict) -> dict:
    """Merge amounts, production, storage and bunker per resource key."""
    merged: dict[str, dict] = {}

    def entry(name):
        resource = Resource.for_name(name)
        return merged.setdefault(resource.key, {"name": resource.name, "order": resource.order})

    for name, values in data.get("resources", {}).items():
        entry(name).update({"amount": values.get("amount"), "per_hour": values.get("per_hour")})
    for field in ("storage", "bunker"):
        for name, value in data.get(field, {}).items():
            for part in name.split("/"):  # "Eis/Wasser" is shared storage
                item = entry(part.strip())
                if field == "storage" and value is None:
                    item["unlimited"] = True
                else:
                    item[field] = value
    return merged


@handles("planet_status")
def save_planet_status(record, paste):
    data = record.data
    if "galaxy" not in data:
        return Outcome("skipped", "Aktiver Planet nicht erkannt.")
    if paste.submitted_by is None:
        return Outcome("skipped", "Unbekannt, wer den Text eingefügt hat.")
    coords = (data["galaxy"], data["system"], data["position"])
    previous = (
        PlanetStatus.objects.filter(
            user=paste.submitted_by,
            galaxy=coords[0],
            system=coords[1],
            position=coords[2],
            seen_at__lt=paste.submitted_at,
        )
        .order_by("-seen_at", "-pk")
        .first()
    )
    warnings = []
    coord_str = f"{coords[0]}:{coords[1]}:{coords[2]}"
    if previous is None:
        warnings.append(f"Für {coord_str} lag bisher kein Wirtschaftsstand vor.")
    elif paste.submitted_at - previous.seen_at > timedelta(days=4):
        warnings.append(
            f"Wirtschaftsstand von {coord_str} war älter als 4 Tage (Stand: {previous.seen_at:%d.%m.%Y %H:%M})."
        )

    population = data.get("population") or {}
    _, created = PlanetStatus.objects.update_or_create(
        paste=paste,
        defaults={
            "user": paste.submitted_by,
            "galaxy": coords[0],
            "system": coords[1],
            "position": coords[2],
            "planet_name": data.get("planet_name", ""),
            "resources": _resources(data),
            "satisfaction": data.get("satisfaction"),
            "fp_per_hour": data.get("fp_per_hour"),
            "population_free": population.get("free"),
            "seen_at": paste.submitted_at,
        },
    )
    PlanetStatus.mark_latest(*coords)
    return Outcome("created" if created else "updated", f"Rohstoffe von {coord_str}", warnings=warnings)
