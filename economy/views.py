import re
from collections import defaultdict
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import Max
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.permissions import economy_required, submit_required
from core.models import Round, SiteSettings
from ingest.handlers import STATUS_LABELS
from ingest.models import Paste
from ingest.parsers.economy_overview import parse_economy
from ingest.parsers.planet_status import parse_status
from ingest.parsers.util import parse_coords

from .handlers import MANUAL_MARK, store_status
from .models import PlanetStatus

UNASSIGNED_DAYS = 7

# Storage is shown as nearly full from this share on.
NEARLY_FULL = 0.9


def _seen_age_style(seen_at) -> str:
    if not seen_at:
        return ""
    days = (timezone.now() - seen_at).total_seconds() / 86400
    if days <= 2:
        return "color: #22c55e;"
    if days <= 4:
        return "color: #eab308;"
    return "color: #ef4444;"


def _cell(values: dict | None) -> dict | None:
    if not values:
        return None
    amount, storage = values.get("amount"), values.get("storage")
    full = bool(amount is not None and storage and not values.get("unlimited") and amount >= storage * NEARLY_FULL)
    return {**values, "full": full}


def _columns(statuses) -> list[tuple[str, str]]:
    seen: dict[str, tuple[int, str]] = {}
    for status in statuses:
        for key, values in status.resources.items():
            seen.setdefault(key, (values.get("order", 100), values.get("name", key)))
    return [(key, name) for key, (_, name) in sorted(seen.items(), key=lambda item: (item[1][0], item[1][1]))]


def _sum(statuses, columns):
    totals = []
    for key, _ in columns:
        amounts = [s.resources.get(key, {}).get("amount") for s in statuses]
        rates = [s.resources.get(key, {}).get("per_hour") for s in statuses]
        totals.append(
            {
                "amount": sum(a for a in amounts if a is not None),
                "per_hour": sum(r for r in rates if r is not None),
            }
        )
    return totals


def system_view_names() -> dict[tuple[int, int, int], tuple[str, str]]:
    """Planet names of the system views: coords -> (owner in lower case, planet name)."""
    from universe.models import Occupation  # the planet owners of the system views

    return {
        (o.planet.galaxy, o.planet.system, o.planet.position): (o.owner.name.lower(), o.planet_name)
        for o in Occupation.objects.filter(owner__isnull=False)
        .exclude(planet_name="")
        .select_related("planet", "owner")
    }


def _names_from_system_views(statuses) -> None:
    """Show the planet name of the system view where it shows the member as owner (user, 2026-12-30: a renamed
    or wrongly named planet takes the name of the newest system view; nothing is saved)."""
    names = system_view_names()
    for status in statuses:
        owner, name = names.get((status.galaxy, status.system, status.position), ("", ""))
        if name and owner == status.user.username.lower():
            status.planet_name = name


def _planets_from_system_views(statuses) -> dict:
    """Per member the planets the system views show as theirs that have no status yet (unsaved statuses)."""
    from universe.models import Occupation

    users = {u.username.lower(): u for u in get_user_model().objects.filter(is_active=True)}
    known = {(st.user_id, st.galaxy, st.system, st.position) for st in statuses}
    unseen = defaultdict(list)
    for o in Occupation.objects.filter(owner__isnull=False).select_related("planet", "owner"):
        user = users.get(o.owner.name.lower())
        if user is None or (user.pk, o.planet.galaxy, o.planet.system, o.planet.position) in known:
            continue
        unseen[user].append(
            PlanetStatus(
                user=user,
                galaxy=o.planet.galaxy,
                system=o.planet.system,
                position=o.planet.position,
                planet_name=o.planet_name,
                resources={},
            )
        )
    for planets in unseen.values():
        planets.sort(key=lambda p: (p.galaxy, p.system, p.position))
    return unseen


def _unseen_row(status, columns, show_user: bool) -> dict:
    return {
        "status": status,
        "age_style": "",
        "cells": [None for _ in columns],
        "show_user": show_user,
        "show_fp": False,
        "fp_per_hour": None,
        "unseen": True,
    }


@economy_required
def overview(request):
    statuses = list(
        PlanetStatus.objects.filter(is_latest=True)
        .select_related("user")
        .order_by("user__username", "galaxy", "system", "position")
    )
    _names_from_system_views(statuses)
    columns = _columns(statuses)
    column_keys = {key for key, _ in columns}

    by_user = defaultdict(list)
    for status in statuses:
        by_user[status.user].append(status)
    # planets the system views show for a member but without a status yet (user, 2026-12-30: a new colony
    # seen in the system view is listed under its owner right away, without amounts)
    unseen = _planets_from_system_views(statuses)

    user_fp: dict[int, float | None] = {}
    for user, planets in by_user.items():
        # FP/h is the player's global rate: the newest planet snapshot counts, not a sum
        rated = [status for status in planets if status.fp_per_hour is not None]
        user_fp[user.pk] = max(rated, key=lambda status: status.seen_at).fp_per_hour if rated else None

    sort = request.GET.get("sort") or "member"
    if sort not in {"member", "seen", "fp"} and sort not in column_keys:
        sort = "member"
    default_dir = "asc" if sort == "member" else "desc"
    direction = request.GET.get("dir") if request.GET.get("dir") in {"asc", "desc"} else default_dir
    reverse = direction == "desc"

    members = []
    if sort == "member":
        ordered_users = sorted(set(by_user) | set(unseen), key=lambda u: u.username.lower(), reverse=reverse)
        for user in ordered_users:
            planets = by_user[user]
            if not planets:
                # only planets from system views: grouped like any member with several planets
                rows = [_unseen_row(p, columns, idx == 0) for idx, p in enumerate(unseen[user])]
                members.append(
                    {
                        "user": user,
                        "rows": rows,
                        "totals": [],
                        "collapsible": len(rows) > 1,
                        "oldest_seen": None,
                        "oldest_style": "",
                        "fp_per_hour": None,
                    }
                )
                continue
            rows = [
                {
                    "status": status,
                    "age_style": _seen_age_style(status.seen_at),
                    "cells": [_cell(status.resources.get(key)) for key, _ in columns],
                    "show_user": idx == 0,
                    "show_fp": idx == 0,
                    "fp_per_hour": user_fp[user.pk],
                }
                for idx, status in enumerate(planets)
            ]
            rows += [_unseen_row(p, columns, False) for p in unseen.get(user, [])]
            oldest = min(planets, key=lambda status: status.seen_at)
            members.append(
                {
                    "user": user,
                    "rows": rows,
                    "totals": _sum(planets, columns),
                    # several planets: one total row, planets fold out (overview.html, app.js)
                    "collapsible": len(rows) > 1,
                    "oldest_seen": oldest.seen_at,
                    "oldest_style": _seen_age_style(oldest.seen_at),
                    "fp_per_hour": user_fp[user.pk],
                }
            )
    else:
        if sort == "seen":
            ordered_statuses = sorted(statuses, key=lambda s: s.seen_at.timestamp(), reverse=reverse)
        elif sort == "fp":
            ordered_statuses = sorted(
                statuses,
                key=lambda s: (user_fp[s.user.pk] is not None, user_fp[s.user.pk] or 0.0),
                reverse=reverse,
            )
        else:
            ordered_statuses = sorted(
                statuses,
                key=lambda s: (
                    s.resources.get(sort, {}).get("per_hour") is not None,
                    s.resources.get(sort, {}).get("per_hour") or 0.0,
                    s.resources.get(sort, {}).get("amount") or 0,
                ),
                reverse=reverse,
            )
        for status in ordered_statuses:
            row = {
                "status": status,
                "age_style": _seen_age_style(status.seen_at),
                "cells": [_cell(status.resources.get(key)) for key, _ in columns],
                "show_user": True,
                "show_fp": True,
                "fp_per_hour": user_fp[status.user.pk],
            }
            members.append({"user": status.user, "rows": [row], "totals": []})
        for user, planets in sorted(unseen.items(), key=lambda item: item[0].username.lower()):
            members += [{"user": user, "rows": [_unseen_row(p, columns, True)], "totals": []} for p in planets]

    total = _sum(statuses, columns)
    for item in total:
        item["per_day"] = item["per_hour"] * 24
    context = {
        "columns": columns,
        "members": members,
        "total": total,
        "fp_total": sum(fp or 0 for fp in user_fp.values()),
        "planet_count": len(statuses),
        "sort": sort,
        "direction": direction,
        "unassigned": unassigned_pastes(request.user) if request.user.can_submit else [],
        "planet_choices": planet_choices(request.user) if request.user.can_submit else [],
    }
    return render(request, "economy/overview.html", context)


def _skipped_status(paste) -> bool:
    """The paste had a planet status that was skipped because the active planet was unknown."""
    return any(
        (entry.get("label") or "").startswith(("Planetenstatus", "Wirtschaft"))
        and entry.get("status") == "skipped"
        and "Aktiver Planet nicht erkannt" in (entry.get("message") or "")
        for entry in (paste.result or [])
    )


def unassigned_pastes(user) -> list:
    """The member's own pastes of the last days whose planet status could not be assigned."""
    since = timezone.now() - timedelta(days=UNASSIGNED_DAYS)
    pastes = Paste.objects.filter(submitted_by=user, submitted_at__gte=since).order_by("-submitted_at")[:50]
    assigned = set(PlanetStatus.objects.filter(paste__in=pastes).values_list("paste_id", flat=True))
    return [paste for paste in pastes if paste.pk not in assigned and _skipped_status(paste)][:10]


def planet_choices(user) -> list[tuple[str, str]]:
    """Known planets of the member: latest statuses and the home planet from the profile."""
    choices: dict[str, str] = {}
    for status in PlanetStatus.objects.filter(user=user, is_latest=True).order_by("galaxy", "system", "position"):
        choices[status.coords] = f"{status.coords} {status.planet_name}".strip()
    home = parse_coords(user.home_planet or "")
    if home:
        coords = f"{home[0]}:{home[1]}:{home[2]}"
        choices.setdefault(coords, f"{coords} (Heimatplanet laut Profil)")
    return list(choices.items())


@submit_required
@require_POST
def assign_status(request, pk):
    """Assign the planet status of an own paste to a planet chosen by hand (phone copies)."""
    paste = get_object_or_404(Paste, pk=pk, submitted_by=request.user)
    coords = parse_coords(request.POST.get("coords_text") or "") or parse_coords(request.POST.get("coords") or "")
    data = parse_status(paste.raw_text) or parse_economy(paste.raw_text)  # also the economy page without sidebar
    if coords is None or data is None:
        messages.error(request, "Bitte einen Planeten wählen oder Koordinaten wie 3:42:3 eingeben.")
        return redirect("economy_overview")
    # chosen by hand: the name stays as known from a system view or the planet's earlier status
    outcome = store_status(request.user, coords, data, paste, name_from_coords="galaxy" in data)
    result = list(paste.result or [])
    for entry in result:
        if (entry.get("label") or "").startswith(("Planetenstatus", "Wirtschaft")) and entry.get("status") == "skipped":
            entry.update(
                {
                    "status": outcome.status,
                    "status_label": STATUS_LABELS.get(outcome.status, outcome.status),
                    "message": f"{outcome.message} {MANUAL_MARK}",
                }
            )
    paste.result = result
    paste.save(update_fields=["result"])
    target = f"{coords[0]}:{coords[1]}:{coords[2]}"
    messages.success(request, f"Planetenstand von Text #{paste.pk} wurde {target} zugeordnet.")
    return redirect("economy_overview")


# Allianz → Parserstände (user, 2026-12-29) -------------------------------------------------------------------------

# newest pastes per member and page looked at for the planets of the buildings and research pages
PARSER_STATUS_DEPTH = 40
# the switch on the buildings page while buildings are hidden ("Ausgeblendete einblenden", "Ausgeblendete
# anzeigen (3)"); when they are shown it reads "Ausgeblendete verbergen". Only this switch: other lines such as a
# filter "… Gebäude anzeigen" say nothing about hidden buildings (user, 2026-12-29: many pages were not counted)
HIDDEN_BUILDINGS_RE = re.compile(r"^(?=.{0,60}$)(?=.*ausgeblendet)(?=.*(einblenden|anzeigen))(?!.*verbergen).*$", re.I)


def buildings_complete(text: str) -> bool:
    """The buildings page with all buildings: hidden ones are shown (or the page has none hidden)."""
    return not any(HIDDEN_BUILDINGS_RE.match(line.strip()) for line in text.splitlines())


def research_complete(text: str) -> bool:
    """The research page with the completed research shown ("Abgeschlossene Forschungen anzeigen")."""
    return "Abgeschlossen" in text.replace("Abgeschlossene Forschungen anzeigen", "")


def age_color(when, site) -> str:
    """The colour of a date by its age, in the three steps of the site settings."""
    if when is None:
        return ""
    hours = (timezone.now() - when).total_seconds() / 3600
    if hours <= site.parser_age_hours_1:
        return site.parser_age_color_1
    if hours <= site.parser_age_hours_2:
        return site.parser_age_color_2
    return site.parser_age_color_3


def _newest_by_planet(user_id: int, parser_key: str, round_no: int, complete, known: dict | None = None) -> dict:
    """Per planet of the member the newest complete page of one kind: coords -> (time, planet name).

    The planet is the one the sidebar of the paste was stored for (Wirtschaft, also when it was found by name,
    by the amounts or assigned by hand); otherwise the coordinates in the sidebar of the text."""
    found: dict[tuple[int, int, int], tuple] = {}
    pastes = list(
        Paste.objects.filter(submitted_by_id=user_id, parser_key=parser_key, round=round_no)
        .exclude(status=Paste.Status.ERROR)
        .order_by("-submitted_at")[:PARSER_STATUS_DEPTH]
    )
    stored = {
        st.paste_id: ((st.galaxy, st.system, st.position), st.planet_name)
        for st in PlanetStatus.objects.filter(paste__in=pastes)
    }
    for paste in pastes:
        text = paste.raw_text
        if paste.pk in stored:
            coords, name = stored[paste.pk]
        else:
            status = parse_status(text) or {}
            if "galaxy" in status:
                coords, name = (status["galaxy"], status["system"], status["position"]), status.get("planet_name") or ""
            else:
                # a copy without coordinates (lines run together, phone): the member's planet of that name, or
                # the only one (user, 2026-12-29: research pages of members with one planet were missing)
                coords = _planet_without_coords(status, known or {})
                if coords is None:
                    continue
                name = (known or {}).get(coords, (None, ""))[1]
        if coords in found or not complete(text):
            continue
        found[coords] = (paste.submitted_at, name)
    return found


def _newest_complete(user_id: int, parser_key: str, round_no: int, complete):
    """The time of the member's newest complete page of one kind, whatever planet it was copied on."""
    pastes = Paste.objects.filter(submitted_by_id=user_id, parser_key=parser_key, round=round_no)
    for paste in pastes.exclude(status=Paste.Status.ERROR).order_by("-submitted_at")[:PARSER_STATUS_DEPTH]:
        if complete(paste.raw_text):
            return paste.submitted_at
    return None


def _planet_without_coords(status: dict, known: dict):
    """The planet of a sidebar without coordinates among the member's known planets (coords -> (time, name))."""
    for key in ("planet_name", "homeworld_name", "active_planet_name"):
        name = (status.get(key) or "").strip().lower()
        if name:
            hits = [c for c, (_, n) in known.items() if (n or "").strip().lower() == name]
            if len(hits) == 1:
                return hits[0]
    # the only planet only when the page says so (a phone copy has no count and may be a new colony)
    if len(known) == 1 and status.get("own_planet_count") == 1:
        return next(iter(known))
    return None


def parser_status(request):
    """When each member last pasted which page: the alliance treasury and research per account; per planet the
    economy (the same "Stand" as the page Wirtschaft: newest sidebar of any page) and buildings. Buildings and
    research pages count only with nothing hidden."""
    site = SiteSettings.load()
    round_no = Round.active().number
    users = list(get_user_model().objects.filter(is_active=True).order_by(Lower("username")))
    ok = [Paste.Status.OK, Paste.Status.PARTIAL]
    treasury = dict(
        Paste.objects.filter(round=round_no, parser_key="alliance_treasury", status__in=ok, submitted_by__isnull=False)
        .values("submitted_by")
        .annotate(newest=Max("submitted_at"))
        .values_list("submitted_by", "newest")
    )
    economy = defaultdict(dict)
    latest = list(PlanetStatus.objects.filter(is_latest=True, user__in=users).select_related("user"))
    _names_from_system_views(latest)
    # planets only known from system views are listed too, without a date
    unseen = {user.pk: planets for user, planets in _planets_from_system_views(latest).items()}
    for st in latest:
        economy[st.user_id][(st.galaxy, st.system, st.position)] = (st.seen_at, st.planet_name)

    def cell(when):
        return {"at": when, "color": age_color(when, site)} if when else None

    rows = []
    for user in users:
        known = economy[user.pk]
        buildings = _newest_by_planet(user.pk, "building_info", round_no, buildings_complete, known)
        # research is the same on every planet (user, 2026-12-29): the newest page, wherever it was copied
        research_at = _newest_complete(user.pk, "research_overview", round_no, research_complete)
        seen_only = {(p.galaxy, p.system, p.position): p.planet_name for p in unseen.get(user.pk, [])}
        planets = sorted(set(economy[user.pk]) | set(buildings) | set(seen_only))
        names = dict(seen_only)
        for source in (buildings, economy[user.pk]):
            for coords, (_, name) in source.items():
                if name:
                    names[coords] = name
        planet_rows = [
            {
                "coords": "{}:{}:{}".format(*coords),
                "name": names.get(coords, ""),
                # the same "Stand" as the page Wirtschaft: the newest sidebar of any page (user, 2026-12-29)
                "economy": cell(economy[user.pk].get(coords, (None,))[0]),
                "buildings": cell(buildings.get(coords, (None,))[0]),
            }
            for coords in planets
        ]
        rows.append(
            {
                "user": user,
                "treasury": cell(treasury.get(user.pk)),
                "research": cell(research_at),
                "planets": planet_rows,
                "span": max(1, len(planet_rows)),
            }
        )
    return render(request, "economy/parser_status.html", {"rows": rows, "site": site})
