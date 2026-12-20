from collections import defaultdict
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Case, Count, F, IntegerField, Max, OuterRef, Prefetch, Q, Subquery, Sum, Value, When
from django.db.models.functions import Coalesce, Lower
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import manager_required, submit_required
from core.models import SiteSettings
from ingest.parsers.util import parse_coords
from scans.models import Planet, ScanReservation
from scans.open_scans import NON_SCANABLE_TYPES
from scans.rating import rate

from . import reservations
from .forms import PLAYER_SORTS, AllianceStatusForm, PlayerFilterForm, ReservationForm
from .models import Alliance, Galaxy, Occupation, PlanetEvent, Player, PlayerScore, Reservation, SolarSystem


def age_bucket(dt, site) -> str:
    if dt is None:
        return ""
    days = (timezone.now() - dt).total_seconds() / 86400
    if days <= site.scan_fresh_days:
        return "fresh"
    if days >= site.scan_old_days:
        return "old"
    return "medium"


PLANET_ORDER = ("planet__galaxy", "planet__system", "planet__position")

# Political map: a system takes the colour of its most important relation.
POLITICAL_ORDER = ["war", "own", "ally", "nap", "neutral"]
OVERVIEW_MODES = [("alter", "Alter"), ("scans", "Scanfortschritt"), ("politik", "Diplomatie")]


def political_state(flags, colonies) -> str:
    for state in POLITICAL_ORDER[:-1]:
        if state in flags:
            return state
    return "neutral" if colonies else ""


def universe_overview(request):
    mode = request.GET.get("ansicht", "scans")
    if mode not in dict(OVERVIEW_MODES):
        mode = "scans"
    site = SiteSettings.load()
    own_tag = site.alliance_tag
    systems = {(s.galaxy, s.system): s for s in SolarSystem.objects.all()}

    colonies = defaultdict(int)
    flags = defaultdict(set)
    for g, s, tag, status in Occupation.objects.filter(owner__isnull=False).values_list(
        "planet__galaxy", "planet__system", "owner__alliance__tag", "owner__alliance__status"
    ):
        colonies[(g, s)] += 1
        if tag and own_tag and tag.lower() == own_tag.lower():
            flags[(g, s)].add("own")
        elif status:
            flags[(g, s)].add(status)
    reserved = set(Reservation.objects.active().values_list("planet__galaxy", "planet__system"))
    occupied_planet_ids = set(Occupation.objects.filter(owner__isnull=False).values_list("planet_id", flat=True))
    geoscanned = set()
    scanable_counts = defaultdict(int)
    scanned_counts = defaultdict(int)
    for pid, g, s, p_type, scan_id in Planet.objects.values_list(
        "id", "galaxy", "system", "planet_type", "latest_geoscan_id"
    ):
        if scan_id is not None:
            geoscanned.add((g, s))
        if pid in occupied_planet_ids:
            continue
        if (p_type or "").strip().lower() not in NON_SCANABLE_TYPES:
            scanable_counts[(g, s)] += 1
            if scan_id is not None:
                scanned_counts[(g, s)] += 1

    planet_max = dict(Planet.objects.values_list("galaxy").annotate(top=Max("system")))
    known = {g.number: g for g in Galaxy.objects.all()}
    # galaxies from the API list: only unlocked ones get a grid, locked ones are listed below
    galaxy_numbers = sorted({g for g, _ in systems} | set(planet_max) | {n for n, g in known.items() if g.unlocked})
    galaxies = []
    for galaxy in galaxy_numbers:
        info = known.get(galaxy)
        top = max(
            [s for g, s in systems if g == galaxy]
            + [planet_max.get(galaxy, 0), (info.system_count or 0) if info else 0]
        )
        cells, counts = [], defaultdict(int)
        for number in range(1, top + 1):
            key = (galaxy, number)
            obj = systems.get(key)
            politics = political_state(flags.get(key, ()), colonies.get(key, 0))
            if politics:
                counts[politics] += 1
            total_scanable = scanable_counts.get(key, 0)
            done_scans = scanned_counts.get(key, 0)
            if obj is not None and obj.scanned_at:
                state = "age-" + age_bucket(obj.scanned_at, site)
                scan_state = "age-fresh" if done_scans >= total_scanable else "age-medium"
                counts["scanned"] += 1
            elif obj is not None and obj.discovered:
                state = "known"
                scan_state = "known"
                counts["discovered"] += 1
            else:
                state = "unknown"
                scan_state = "unknown"

            cells.append(
                {
                    "number": number,
                    "obj": obj,
                    "state": state,
                    "scan_state": scan_state,
                    "scan_done": done_scans,
                    "scan_total": total_scanable,
                    "politics": politics,
                    "colonies": colonies.get(key, 0),
                    "flags": sorted(flags.get(key, ())),
                    "reserved": key in reserved,
                    "geo": key in geoscanned,
                }
            )

        galaxies.append({"number": galaxy, "cells": cells, "counts": counts, "size": top, "info": info})

    context = {
        "mode": mode,
        "modes": OVERVIEW_MODES,
        "galaxies": galaxies,
        "locked_galaxies": [g for n, g in sorted(known.items()) if n not in galaxy_numbers],
        "stats": {
            "players": Player.objects.count(),
            "alliances": Alliance.objects.count(),
            "colonies": sum(colonies.values()),
            "reservations": Reservation.objects.active().count(),
        },
    }
    return render(request, "universe/overview.html", context)


def _percent(part, total):
    return round(100 * part / total, 1) if total else None


def statistics(request):
    """Per galaxy: how much of it we know and who lives there. Per alliance: colonies by galaxy
    and the share of all known colonies and of all alliance points."""
    site = SiteSettings.load()
    known = {g.number: g for g in Galaxy.objects.all()}
    system_rows = SolarSystem.objects.values_list("galaxy", "system", "discovered", "scanned_at")
    colonies = list(
        Occupation.objects.filter(owner__isnull=False).values_list(
            "planet__galaxy", "planet__system", "owner_id", "owner__alliance_id"
        )
    )
    geo = dict(
        Planet.objects.filter(latest_geoscan__isnull=False).values_list("galaxy").annotate(n=Count("pk")).order_by()
    )

    per_galaxy = defaultdict(lambda: {"top": 0, "known": 0, "viewed": 0, "players": set(), "alliances": set()})
    for galaxy, system, discovered, scanned_at in system_rows:
        row = per_galaxy[galaxy]
        row["top"] = max(row["top"], system)
        row["known"] += bool(discovered or scanned_at)
        row["viewed"] += scanned_at is not None
    colony_count = defaultdict(int)
    for galaxy, system, owner, alliance in colonies:
        row = per_galaxy[galaxy]
        row["top"] = max(row["top"], system)
        row["players"].add(owner)
        if alliance:
            row["alliances"].add(alliance)
        colony_count[galaxy] += 1
    for number, info in known.items():
        if info.unlocked or number in per_galaxy:
            per_galaxy[number]["top"] = max(per_galaxy[number]["top"], info.system_count or 0)

    galaxies = []
    for number in sorted(per_galaxy):
        row = per_galaxy[number]
        size = row["top"]
        galaxies.append(
            {
                "number": number,
                "info": known.get(number),
                "size": size,
                "known": row["known"],
                "viewed": row["viewed"],
                "known_pct": _percent(row["known"], size),
                "viewed_pct": _percent(row["viewed"], size),
                "colonies": colony_count[number],
                "players": len(row["players"]),
                "alliances": len(row["alliances"]),
                "geoscans": geo.get(number, 0),
            }
        )
    totals = {key: sum(g[key] for g in galaxies) for key in ("size", "known", "viewed", "colonies", "geoscans")}
    totals["known_pct"] = _percent(totals["known"], totals["size"])
    totals["viewed_pct"] = _percent(totals["viewed"], totals["size"])
    totals["players"] = len({owner for _, _, owner, _ in colonies})
    totals["alliances"] = len({alliance for *_, alliance in colonies if alliance})

    # alliances: colonies per galaxy, shares of colonies and points
    columns = [g["number"] for g in galaxies if g["colonies"]]
    by_alliance = defaultdict(lambda: defaultdict(int))
    players_by_alliance = defaultdict(set)
    for galaxy, _, owner, alliance in colonies:
        by_alliance[alliance][galaxy] += 1
        players_by_alliance[alliance].add(owner)
    all_points = Alliance.objects.aggregate(total=Sum("points"))["total"] or 0
    alliance_objs = Alliance.objects.in_bulk([pk for pk in by_alliance if pk])
    alliances = []
    for pk, counts in by_alliance.items():
        alliance = alliance_objs.get(pk)
        total = sum(counts.values())
        alliances.append(
            {
                "alliance": alliance,
                "dip": alliance.status_for(site.alliance_tag) if alliance else "",
                "players": len(players_by_alliance[pk]),
                "colonies": total,
                "per_galaxy": [counts.get(number, 0) for number in columns],
                "colony_pct": _percent(total, len(colonies)),
                "points_pct": _percent(alliance.points or 0, all_points) if alliance and alliance.points else None,
            }
        )
    alliances.sort(
        key=lambda r: (r["alliance"] is None, -r["colonies"], r["alliance"].tag.lower() if r["alliance"] else "")
    )
    context = {"galaxies": galaxies, "totals": totals, "columns": columns, "alliances": alliances}
    return render(request, "universe/statistics.html", context)


def member_planets(request):
    """Known planets of the active members, matched by in-game name (= username, any case)."""
    members = list(get_user_model().objects.filter(is_active=True).order_by("username"))
    by_name = {member.username.lower(): member for member in members}
    occupations = (
        Occupation.objects.annotate(owner_lower=Lower("owner__name"))
        .filter(owner_lower__in=list(by_name))
        .select_related("planet", "planet__latest_geoscan", "owner")
        .order_by(*PLANET_ORDER)
    )
    planets = defaultdict(list)
    for occupation in occupations:
        planets[by_name[occupation.owner.name.lower()].pk].append(occupation)
    rows = [(member, planets.get(member.pk, [])) for member in members]
    rows.sort(key=lambda row: (not row[1], row[0].username.lower()))
    total = sum(len(found) for _, found in rows)
    return render(request, "universe/member_planets.html", {"rows": rows, "total": total})


def system_detail(request, galaxy, system):
    site = SiteSettings.load()
    solar = SolarSystem.objects.filter(galaxy=galaxy, system=system).select_related("scanned_by").first()
    planets = {
        p.position: p
        for p in Planet.objects.filter(galaxy=galaxy, system=system).select_related(
            "occupation__owner__alliance", "latest_geoscan"
        )
    }
    if solar is None and not planets:
        raise Http404("Zu diesem System gibt es noch keine Daten.")
    planet_vals = list(planets.values())
    reservations = {
        r.planet_id: r for r in Reservation.objects.active().filter(planet__in=planet_vals).select_related("user")
    }
    scan_reservations = {
        r.planet_id: r for r in ScanReservation.objects.active().filter(planet__in=planet_vals).select_related("user")
    }
    count = max([(solar.position_count or 0) if solar else 0, *planets])
    rows = []
    for position in range(1, count + 1):
        planet = planets.get(position)
        occupation = getattr(planet, "occupation", None) if planet else None
        scan = planet.latest_geoscan if planet else None
        owner = occupation.owner if occupation else None
        rows.append(
            {
                "position": position,
                "planet": planet,
                "occupation": occupation,
                "owner": owner,
                "dip": owner.alliance.status_for(site.alliance_tag) if owner and owner.alliance else "",
                "scan": scan,
                "rating": rate(scan, site) if scan else None,
                "scan_reservation": scan_reservations.get(planet.pk) if planet else None,
                "reservation": reservations.get(planet.pk) if planet else None,
                "free": planet is not None and occupation is not None and owner is None,
            }
        )
    events = PlanetEvent.objects.filter(planet__galaxy=galaxy, planet__system=system).select_related("planet")[:20]
    context = {
        "galaxy": galaxy,
        "system": system,
        "solar": solar,
        "rows": rows,
        "events": events,
        "age": age_bucket(solar.scanned_at, site) if solar else "",
        "reserve_form": ReservationForm(can_choose_user=request.user.can_manage_members),
        "prev": system - 1 if system > 1 else None,
        "next": system + 1,
    }
    return render(request, "universe/system_detail.html", context)


def _annotate_sort_coords(players):
    """Annotate first_galaxy/first_system/first_position for sorting by coordinates.

    Order of preference: the home planet from the member's iudb profile, then the planet whose
    object is "Heimatplanet" in the system view, then the first known planet (lowest coordinates).
    Players without any planet get NULL and are sorted last.
    """
    homes = {}
    members = get_user_model().objects.exclude(home_planet="")
    for username, home_planet in members.values_list("username", "home_planet"):
        coords = parse_coords(home_planet)
        if coords:
            homes[username.lower()] = coords
    players = players.annotate(lower_name=Lower("name"))
    # the "Heimatplanet" first, then by coordinates
    not_home = Case(
        When(planet__object_type__iexact="Heimatplanet", then=Value(0)), default=Value(1), output_field=IntegerField()
    )
    first = Occupation.objects.filter(owner=OuterRef("pk")).order_by(not_home.asc(), *PLANET_ORDER)
    annotations = {}
    for index, part in enumerate(("galaxy", "system", "position")):
        planet = Subquery(first.values(f"planet__{part}")[:1])
        if homes:
            home = Case(
                *(When(lower_name=name, then=Value(coords[index])) for name, coords in homes.items()),
                default=None,
                output_field=IntegerField(),
            )
            annotations[f"first_{part}"] = Coalesce(home, planet, output_field=IntegerField())
        else:
            annotations[f"first_{part}"] = planet
    return players.annotate(**annotations)


def _player_filter(data, own_tag, prefix=""):
    """Q object for the player filters; prefix "owner__" applies it to occupations."""
    q = Q()
    if data["q"]:
        q &= Q(**{f"{prefix}name__icontains": data["q"].strip()})
    if data["alliance"]:
        q &= Q(**{f"{prefix}alliance__tag": data["alliance"]})
    status = data["status"]
    if status == "own":
        q &= Q(**{f"{prefix}alliance__tag__iexact": own_tag}) if own_tag else Q(pk__in=[])
    elif status in {"ally", "nap", "war"}:
        q &= Q(**{f"{prefix}alliance__status": status})
    elif status == "neutral":
        q &= Q(**{f"{prefix}alliance__status": ""})
        if own_tag:
            q &= ~Q(**{f"{prefix}alliance__tag__iexact": own_tag})
    elif status == "none":
        q &= Q(**{f"{prefix}alliance__isnull": True})
    return q


def _nulls_last(field):
    return F(field.lstrip("-")).desc(nulls_last=True) if field.startswith("-") else F(field).asc(nulls_last=True)


def _player_queryset(form, own_tag):
    players = Player.objects.select_related("alliance").annotate(planet_count=Count("planets"))
    sort = "points"
    if form.is_valid():
        data = form.cleaned_data
        players = players.filter(_player_filter(data, own_tag))
        if data["galaxy"] is not None:
            players = players.filter(planets__planet__galaxy=data["galaxy"]).distinct()
        sort = data.get("sort") or "points"
    order = PLAYER_SORTS.get(sort, PLAYER_SORTS["points"])
    if sort == "coords":
        players = _annotate_sort_coords(players)
        return players.order_by(*(F(field).asc(nulls_last=True) for field in order[:3]), "name"), sort
    if sort in {"points", "rank", "seen"}:
        return players.order_by(_nulls_last(order[0]), "name"), sort
    return players.order_by(*order), sort


PLANET_ROW_SORTS = {
    "points": ["-owner__points", "owner__name"],
    "rank": ["owner__rank", "owner__name"],
    "name": ["owner__name"],
    "planets": ["-planet_count", "owner__name"],
    "coords": [],
    "seen": ["-owner__last_seen_at", "owner__name"],
}


def _planet_rows_queryset(form, own_tag):
    """One row per owned planet ("Planeten einzeln auflisten"); coordinates sort by that planet."""
    occupations = Occupation.objects.filter(owner__isnull=False).select_related("planet", "owner", "owner__alliance")
    data = form.cleaned_data
    occupations = occupations.filter(_player_filter(data, own_tag, prefix="owner__"))
    if data["galaxy"] is not None:
        occupations = occupations.filter(planet__galaxy=data["galaxy"])
    same_owner = Occupation.objects.filter(owner=OuterRef("owner"))
    planet_count = same_owner.values("owner").annotate(n=Count("pk")).values("n")
    occupations = occupations.annotate(planet_count=Subquery(planet_count, output_field=IntegerField()))
    sort = data.get("sort") or "points"
    order = PLANET_ROW_SORTS.get(sort, PLANET_ROW_SORTS["points"])
    return occupations.order_by(*(_nulls_last(field) for field in order), *PLANET_ORDER), sort


def _planets_prefetch():
    return Prefetch("planets", queryset=Occupation.objects.select_related("planet").order_by(*PLANET_ORDER))


def player_list(request):
    site = SiteSettings.load()
    form = PlayerFilterForm(request.GET or None)
    per_planet = form.is_valid() and form.cleaned_data["per_planet"]
    if per_planet:
        occupations, sort = _planet_rows_queryset(form, site.alliance_tag)
        page = Paginator(occupations, 100).get_page(request.GET.get("page"))
        entries = [(o.owner, o.planet_count, [o]) for o in page]
    else:
        players, sort = _player_queryset(form, site.alliance_tag)
        players = players.prefetch_related(_planets_prefetch())
        page = Paginator(players, 100).get_page(request.GET.get("page"))
        entries = [(player, player.planet_count, player.planets.all()) for player in page]
    members = {name.lower() for name in get_user_model().objects.values_list("username", flat=True)}
    rows = [
        (
            player,
            player.alliance.status_for(site.alliance_tag) if player.alliance else "",
            player.name.lower() in members,
            planet_count,
            planets,
        )
        for player, planet_count, planets in entries
    ]
    context = {"form": form, "page": page, "rows": rows, "sort": sort, "per_planet": per_planet}
    template = "universe/_player_table.html" if request.headers.get("HX-Request") else "universe/player_list.html"
    return render(request, template, context)


def player_detail(request, pk):
    site = SiteSettings.load()
    player = get_object_or_404(Player.objects.select_related("alliance"), pk=pk)
    occupations = player.planets.select_related("planet", "planet__latest_geoscan").order_by(*PLANET_ORDER)
    planets = [(o, rate(o.planet.latest_geoscan, site) if o.planet.latest_geoscan else None) for o in occupations]
    scores = list(PlayerScore.objects.filter(player=player, category="total").order_by("recorded_at"))
    events = PlanetEvent.objects.filter(Q(old_owner__iexact=player.name) | Q(new_owner__iexact=player.name))
    context = {
        "player": player,
        "dip": player.alliance.status_for(site.alliance_tag) if player.alliance else "",
        "planets": planets,
        "scores": scores[-30:],
        "spark": _sparkline([s.points for s in scores[-30:] if s.points is not None]),
        "events": events.select_related("planet")[:30],
    }
    return render(request, "universe/player_detail.html", context)


def _sparkline(values, width=240, height=40):
    if len(values) < 2:
        return ""
    low, high = min(values), max(values)
    span = (high - low) or 1
    step = width / (len(values) - 1)
    return " ".join(f"{i * step:.1f},{height - (v - low) / span * (height - 4) - 2:.1f}" for i, v in enumerate(values))


def alliance_list(request):
    site = SiteSettings.load()
    alliances = Alliance.objects.annotate(
        player_count=Count("players", distinct=True), planet_count=Count("players__planets", distinct=True)
    )
    alliances = alliances.order_by(F("rank").asc(nulls_last=True), "tag")
    rows = [(a, a.status_for(site.alliance_tag)) for a in alliances]
    return render(request, "universe/alliance_list.html", {"rows": rows})


def alliance_detail(request, pk):
    site = SiteSettings.load()
    alliance = get_object_or_404(Alliance, pk=pk)
    players = (
        alliance.players.annotate(planet_count=Count("planets"))
        .prefetch_related(_planets_prefetch())
        .order_by("-points", "name")
    )
    context = {
        "ally": alliance,  # "alliance" is taken by the site settings context processor
        "dip": alliance.status_for(site.alliance_tag),
        "players": players,
        "form": AllianceStatusForm(instance=alliance),
        "is_own": alliance.status_for(site.alliance_tag) == "own",
    }
    return render(request, "universe/alliance_detail.html", context)


@require_POST
@manager_required
def alliance_status(request, pk):
    ally = get_object_or_404(Alliance, pk=pk)
    form = AllianceStatusForm(request.POST, instance=ally)
    if form.is_valid():
        ally = form.save(commit=False)
        ally.status_updated_at = timezone.now()
        ally.save()
        AuditEvent.log(request, "alliance.status", f"Diplomatie [{ally.tag}] geändert", data={"note": ally.status_note})
        messages.success(request, f"Status von [{ally.tag}] gespeichert.")
    return _back(request, ally.get_absolute_url())


def reservation_list(request):
    now = timezone.now()
    active = Reservation.objects.active().select_related("planet", "user", "planet__latest_geoscan")
    cutoff = now - timedelta(days=14)
    ended = (
        Reservation.objects.filter(
            Q(released_at__gte=cutoff) | Q(released_at__isnull=True, expires_at__lte=now, expires_at__gte=cutoff)
        )
        .select_related("planet", "user")
        .order_by("-expires_at")[:50]
    )
    return render(request, "universe/reservation_list.html", {"active": active, "ended": ended})


@require_POST
@submit_required
def reservation_create(request):
    form = ReservationForm(request.POST, can_choose_user=request.user.can_manage_members)
    if not form.is_valid():
        messages.error(request, "Reservierung ungültig.")
        return _back(request, "reservation_list")
    planet = get_object_or_404(Planet.objects.select_related("occupation__owner"), pk=form.cleaned_data["planet"])
    user = form.cleaned_data.get("user") or request.user
    occupation = getattr(planet, "occupation", None)
    if occupation is not None and occupation.owner_id:
        messages.error(request, f"{planet.coords} ist besiedelt und kann nicht reserviert werden.")
        return _back(request, "reservation_list")
    try:
        reservations.reserve(request, planet, user, note=form.cleaned_data["note"])
    except reservations.ReservationError as error:
        messages.error(request, str(error))
    else:
        days = SiteSettings.load().reservation_days
        messages.success(request, f"{planet.coords} ist für {user} reserviert ({days} Tage).")
    return _back(request, "reservation_list")


def _change_reservation(request, pk, action, done):
    reservation = get_object_or_404(Reservation.objects.select_related("planet", "user"), pk=pk)
    if not reservations.may_change(request.user, reservation):
        messages.error(request, "Nur die eigene Reservierung oder als Admin.")
    elif reservation.is_active:
        action(request, reservation)
        messages.success(request, f"Reservierung für {reservation.planet.coords} {done}.")
    return _back(request, "reservation_list")


@require_POST
@submit_required
def reservation_release(request, pk):
    return _change_reservation(request, pk, reservations.release, "freigegeben")


@require_POST
@submit_required
def reservation_extend(request, pk):
    return _change_reservation(request, pk, reservations.extend, "verlängert")


def _back(request, fallback):
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure()):
        return redirect(target)
    return redirect(fallback)
