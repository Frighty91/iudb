from datetime import timedelta

from ingest.handlers import Outcome, handles
from techtree.models import Resource

from .models import PlanetStatus, VisionBonus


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


MATCH_MAX_AGE = timedelta(hours=48)


def _match_by_values(user, data: dict, seen_at) -> tuple[int, int, int] | None:
    """Sidebar without active planet (some phone copies): the member's planet whose last status,
    projected with its hourly rates, fits the new amounts. Only a unique fit counts."""
    if seen_at is None:
        return None
    amounts = {
        Resource.for_name(name).key: values.get("amount")
        for name, values in data.get("resources", {}).items()
        if values.get("amount") is not None
    }
    if len(amounts) < 4:
        return None
    fits = []
    for status in PlanetStatus.objects.filter(user=user, is_latest=True):
        age = seen_at - status.seen_at
        if age < timedelta(0) or age > MATCH_MAX_AGE:
            continue
        hours = age.total_seconds() / 3600
        compared = matched = 0
        for key, amount in amounts.items():
            old = status.resources.get(key) or {}
            if old.get("amount") is None:
                continue
            predicted = old["amount"] + (old.get("per_hour") or 0) * hours
            compared += 1
            if abs(amount - predicted) <= max(25, 0.02 * abs(predicted)):
                matched += 1
        if compared >= 4 and matched >= compared - 1:
            fits.append((status.galaxy, status.system, status.position))
    return fits[0] if len(set(fits)) == 1 else None


def _owned_planet(user, name: str) -> tuple[int, int, int] | None:
    """The member's planet of that name in the universe (owner = player of the member's name)."""
    from universe.models import Occupation  # the planet owners of the system views

    found = {
        (o.planet.galaxy, o.planet.system, o.planet.position)
        for o in Occupation.objects.filter(owner__name__iexact=user.username, planet_name__iexact=name).select_related(
            "planet"
        )
    }
    return found.pop() if len(found) == 1 else None


def _owned_names(user) -> dict[tuple[int, int, int], str]:
    """The member's planets in the system views: coords -> planet name."""
    from universe.models import Occupation

    return {
        (o.planet.galaxy, o.planet.system, o.planet.position): o.planet_name
        for o in Occupation.objects.filter(owner__name__iexact=user.username).select_related("planet")
        if o.planet_name
    }


def _owned_count(user) -> int:
    """How many planets the system views show for the member."""
    from universe.models import Occupation

    return Occupation.objects.filter(owner__name__iexact=user.username).count()


def _resolve_coords(user, data: dict, seen_at=None) -> tuple[int, int, int] | None:
    if "galaxy" in data:
        return (data["galaxy"], data["system"], data["position"])

    user_planets = list(
        PlanetStatus.objects.filter(user=user, is_latest=True).values_list(
            "galaxy", "system", "position", "planet_name"
        )
    )
    for name in (data.get("homeworld_name"), data.get("active_planet_name")):
        name = (name or "").strip()
        if not name:
            continue
        # the system view ties name and coordinates; stored names may be wrong (user, 2026-12-30)
        owned = _owned_planet(user, name)
        if owned is not None:
            return owned
        # a stored name the system view contradicts (the planet there has another name) does not count
        views = _owned_names(user)
        if name:
            by_name = [
                p[:3]
                for p in user_planets
                if p[3].strip().lower() == name.lower() and views.get(p[:3], name).lower() == name.lower()
            ]
            if len(by_name) == 1:
                return by_name[0]
            # also an older status of the planet (another member's newer status of the same coordinates)
            if not by_name:
                older = {
                    p[:3]
                    for p in PlanetStatus.objects.filter(user=user).values_list(
                        "galaxy", "system", "position", "planet_name"
                    )
                    if p[3].strip().lower() == name.lower()
                }
                if len(older) == 1:
                    return older.pop()

    if data.get("own_planet_count") == 1 and len(user_planets) == 1 and _owned_count(user) <= 1:
        return user_planets[0][:3]

    return _match_by_values(user, data, seen_at)


MANUAL_MARK = "(von Hand zugeordnet)"
SKIP_MESSAGE = "Aktiver Planet nicht erkannt. Unter Wirtschaft lässt sich der Planet zuordnen."


def skip_message(user, data: dict) -> str:
    """Why the planet was not found and what the page needs (user, 2026-12-30)."""
    name = (data.get("homeworld_name") or data.get("active_planet_name") or "").strip()
    known = sorted(
        {
            (p.galaxy, p.system, p.position, p.planet_name)
            for p in PlanetStatus.objects.filter(user=user, is_latest=True).only(
                "galaxy", "system", "position", "planet_name"
            )
        }
    )
    known_text = ", ".join(f"{g}:{s}:{p} {n}".strip() for g, s, p, n in known) or "noch keiner"
    if name:
        reason = (
            f"„{name}“ passt zu keinem bekannten Planeten von {user} (bekannt: {known_text}) und steht auch in"
            f" keiner eingefügten Systemansicht als Planet von {user}."
        )
    else:
        reason = "Die Seite nennt weder Koordinaten noch einen Planetennamen."
    return (
        f"Aktiver Planet nicht erkannt: {reason} Damit er erkannt wird: die Seite mit Seitenleiste kopieren"
        " (Strg+A am PC, mit „AKTIVER PLANET“ und Koordinaten), einmal die Heimatwelt-Seite dieses Planeten"
        " (mit „PLANETENÜBERSICHT [g:s:p] Name“) oder die Systemansicht seines Systems einfügen und die Seite"
        " neu auswerten. Sonst unter Wirtschaft von Hand zuordnen."
    )


@handles("planet_status")
def save_planet_status(record, paste):
    data = record.data
    if paste.submitted_by is None:
        return Outcome("skipped", "Unbekannt, wer den Text eingefügt hat.")

    # a planet assigned by hand (Wirtschaft, "Planet zuordnen") stays on reparse; one found automatically is
    # found again (user, 2026-12-30: a wrong automatic match stuck on reparse)
    manual = any(MANUAL_MARK in (entry.get("message") or "") for entry in (paste.result or []))
    assigned = (
        PlanetStatus.objects.filter(paste=paste).values_list("galaxy", "system", "position").first() if manual else None
    )
    if "galaxy" in data or not assigned:
        coords = _resolve_coords(paste.submitted_by, data, paste.submitted_at)
    else:
        coords = assigned
    if coords is None:
        return Outcome("skipped", skip_message(paste.submitted_by, data))
    # found without coordinates (amounts, only planet): never put a page naming another planet on it
    # (user, 2026-12-30: the page of the colony Aurora overwrote the home world 3:66:8)
    if "galaxy" not in data and not assigned:
        page_name = (data.get("homeworld_name") or data.get("active_planet_name") or "").strip().lower()
        known_name = (
            (
                PlanetStatus.objects.filter(
                    user=paste.submitted_by, galaxy=coords[0], system=coords[1], position=coords[2]
                )
                .order_by("-seen_at", "-pk")
                .values_list("planet_name", flat=True)
                .first()
                or ""
            )
            .strip()
            .lower()
        )
        if page_name and known_name and page_name != known_name:
            return Outcome("skipped", skip_message(paste.submitted_by, data))
    # the name counts only with coordinates from the page
    outcome = store_status(paste.submitted_by, coords, data, paste, name_from_coords="galaxy" in data)
    if assigned and "galaxy" not in data:
        outcome = Outcome(outcome.status, f"{outcome.message} {MANUAL_MARK}", outcome.url)
    return outcome


def _note_home_planet(user, coord_str: str, data: dict) -> None:
    """The member's home planet from the page (user, 2026-12-27): the sidebar names the active planet "Heimatwelt",
    or the member has only one planet. Taken over as home planet while it is set to automatic."""
    if not (data.get("homeworld_name") or data.get("own_planet_count") == 1):
        return
    changed = []
    if user.auto_home_planet != coord_str:
        user.auto_home_planet = coord_str
        changed.append("auto_home_planet")
    if user.home_planet_auto and user.home_planet != coord_str:
        user.home_planet = coord_str
        changed.append("home_planet")
    if changed:
        user.save(update_fields=changed)


def set_vision_bonus(user, coords: tuple[int, int, int], bonus: int) -> None:
    VisionBonus.objects.update_or_create(
        user=user, galaxy=coords[0], system=coords[1], position=coords[2], defaults={"bonus": bonus}
    )


def vision_bonuses(user) -> dict[tuple[int, int, int], int]:
    return {
        (v.galaxy, v.system, v.position): v.bonus
        for v in VisionBonus.objects.filter(user=user).only("galaxy", "system", "position", "bonus")
    }


def detect_home_planet(user, limit: int = 60) -> str:
    """The home planet from the member's stored planet pages, newest first (for switching back to automatic
    before a new page was pasted): the page whose sidebar marks the active planet "Heimatwelt", or the only planet."""
    from ingest.parsers.planet_status import parse_status

    statuses = PlanetStatus.objects.filter(user=user).select_related("paste").order_by("-seen_at", "-pk")[:limit]
    for status in statuses:
        data = parse_status(status.paste.raw_text) or {}
        if data.get("homeworld_name") or data.get("own_planet_count") == 1:
            return f"{status.galaxy}:{status.system}:{status.position}"
    planets = set(PlanetStatus.objects.filter(user=user, is_latest=True).values_list("galaxy", "system", "position"))
    if len(planets) == 1:
        return "{}:{}:{}".format(*planets.pop())
    return ""


def store_status(user, coords, data: dict, paste, name_from_coords: bool | None = None) -> Outcome:
    """Save the sidebar status of ``paste`` for the planet ``coords`` of ``user``.

    The planet name is taken from the page only when the page itself gives the coordinates (home or colony page,
    sidebar with coordinates, system table in the same text); otherwise it comes from a system view of the planet
    or its earlier status (user, 2026-12-30)."""
    previous = (
        PlanetStatus.objects.filter(
            user=user,
            galaxy=coords[0],
            system=coords[1],
            position=coords[2],
            seen_at__lt=paste.submitted_at,
        )
        .order_by("-seen_at", "-pk")
        .first()
    )
    coord_str = f"{coords[0]}:{coords[1]}:{coords[2]}"
    _note_home_planet(user, coord_str, data)
    msg = f"Rohstoffe von {coord_str}"
    if previous is None:
        msg += f" (Für {coord_str} lag bisher kein Wirtschaftsstand vor.)"
    elif paste.submitted_at - previous.seen_at > timedelta(days=4):
        msg += (
            f" (Warnung: Wirtschaftsstand von {coord_str} war älter als 4 Tage"
            f" (Stand: {previous.seen_at:%d.%m.%Y %H:%M}).)"
        )

    planet_name = data.get("planet_name") or data.get("active_planet_name") or data.get("homeworld_name") or ""
    if name_from_coords is None:
        name_from_coords = "galaxy" in data
    if not name_from_coords:
        # without coordinates on the page the name comes from where it is tied to them: the planet's earlier
        # status or a system view (user, 2026-12-30: "Systemübersicht oder Heimatwelt/Kolonie")
        from universe.models import Occupation

        seen = (
            Occupation.objects.filter(planet__galaxy=coords[0], planet__system=coords[1], planet__position=coords[2])
            .values_list("planet_name", flat=True)
            .first()
        )
        planet_name = seen or (previous.planet_name if previous is not None else "") or planet_name
    population = data.get("population") or {}
    resources = _resources(data)
    satisfaction, fp_per_hour, free = data.get("satisfaction"), data.get("fp_per_hour"), population.get("free")
    # the economy page without sidebar (user, 2026-12-30) has no storage, satisfaction or research points:
    # they stay as in the planet's previous status
    if "storage" not in data and previous is not None:
        for key, old in (previous.resources or {}).items():
            if key in resources:
                for field in ("storage", "bunker", "unlimited"):
                    if field in old and field not in resources[key]:
                        resources[key][field] = old[field]
        satisfaction = previous.satisfaction if satisfaction is None else satisfaction
        fp_per_hour = previous.fp_per_hour if fp_per_hour is None else fp_per_hour
        free = previous.population_free if free is None else free
    moved_from = PlanetStatus.objects.filter(paste=paste).values_list("galaxy", "system", "position").first()
    _, created = PlanetStatus.objects.update_or_create(
        paste=paste,
        defaults={
            "user": user,
            "galaxy": coords[0],
            "system": coords[1],
            "position": coords[2],
            "planet_name": planet_name,
            "resources": resources,
            "satisfaction": satisfaction,
            "fp_per_hour": fp_per_hour,
            "population_free": free,
            "seen_at": paste.submitted_at,
        },
    )
    PlanetStatus.mark_latest(*coords)
    # moved to another planet on reparse: the old planet shows its previous status again
    if moved_from and tuple(moved_from) != tuple(coords):
        PlanetStatus.mark_latest(*moved_from)
    return Outcome("created" if created else "updated", msg)
