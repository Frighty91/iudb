from datetime import datetime

from django.urls import reverse

from ingest.handlers import Outcome, handles

from .models import GeoScan, Planet, ScanReservation

SCAN_FIELDS = [
    "planet_type",
    "object_type",
    "life_conditions",
    "ice_amount",
    "iron_density",
    "chem_density",
    "ice_density",
    "gravity",
    "has_moon",
    "specials",
]


@handles("geo_scan")
def save_geo_scan(record, paste):
    data = record.data
    planet, _ = Planet.objects.get_or_create(galaxy=data["galaxy"], system=data["system"], position=data["position"])
    ScanReservation.objects.filter(planet=planet).delete()

    estimated = data.get("reported_at") is None
    reported_at = paste.submitted_at if estimated else datetime.fromisoformat(data["reported_at"])

    values = {name: data.get(name) for name in SCAN_FIELDS}
    for text_field in ("planet_type", "object_type", "specials"):
        values[text_field] = (values[text_field] or "")[: GeoScan._meta.get_field(text_field).max_length]
    values["extra"] = data.get("extra") or {}

    url = reverse("planet_detail", args=[planet.galaxy, planet.system, planet.position])
    existing = GeoScan.objects.filter(planet=planet, reported_at=reported_at).first()
    if existing is not None and existing.paste_id != paste.pk:
        return Outcome("duplicate", f"Bericht wurde schon von {existing.submitted_by or '?'} eingefügt.", url)

    if existing is None:
        scan = GeoScan.objects.create(
            planet=planet,
            reported_at=reported_at,
            reported_at_estimated=estimated,
            submitted_by=paste.submitted_by,
            paste=paste,
            **values,
        )
        planet.refresh_latest()
        is_older = planet.latest_geoscan_id != scan.pk
        return Outcome("created", "älter als der aktuelle Scan" if is_older else "", url)

    changed = [name for name, value in values.items() if getattr(existing, name) != value]
    if not changed:
        return Outcome("unchanged", "", url)
    for name in changed:
        setattr(existing, name, values[name])
    existing.save()
    planet.refresh_latest()
    return Outcome("updated", "geändert: " + ", ".join(changed), url)
