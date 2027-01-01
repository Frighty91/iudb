"""The member's own planets for the target selection of an order (user, 2027-01-01)."""

from ingest.parsers.util import parse_coords


def own_planets(user) -> list[tuple[str, str]]:
    """(coords, label) of the member's planets: home planet, planets with a status (Wirtschaft) and planets
    the system views show as theirs. Home planet first, then by coordinates."""
    from economy.models import PlanetStatus
    from universe.models import Occupation

    names: dict[tuple[int, int, int], str] = {}
    home = parse_coords(user.home_planet)
    for st in PlanetStatus.objects.filter(user=user, is_latest=True):
        names[(st.galaxy, st.system, st.position)] = st.planet_name or ""
    for o in Occupation.objects.filter(owner__name__iexact=user.username).select_related("planet"):
        coords = (o.planet.galaxy, o.planet.system, o.planet.position)
        if o.planet_name or coords not in names:
            names[coords] = o.planet_name or names.get(coords, "")
    if home and home not in names:
        names[home] = ""
    ordered = sorted(names, key=lambda c: (c != home, c))
    result = []
    for coords in ordered:
        text = "{}:{}:{}".format(*coords)
        label = text + (f" {names[coords]}" if names[coords] else "") + (" (Heimatplanet)" if coords == home else "")
        result.append((text, label))
    return result
