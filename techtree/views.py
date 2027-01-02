import base64
import hashlib
import json
import secrets
import zlib
from datetime import UTC, timedelta
from itertools import groupby
from operator import attrgetter
from pathlib import Path

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import F, Max, Prefetch, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import permission_flag_required, submit_required
from ingest.models import Paste
from ingest.parsers.building_info import BuildingInfoParser, parse_build_queue
from ingest.parsers.economy_overview import parse_economy
from ingest.parsers.planet_status import parse_build_status, parse_research_status, parse_status

from .graph import ancestors, buildable_ids, graph_json, plan_for
from .models import (
    Cost,
    OwnedTech,
    PlannerCalendar,
    PlannerResult,
    PlannerState,
    Requirement,
    SavedPlan,
    TechItem,
    TechItemRevision,
)
from .ships import hidden_ship_ids, offered_ship_ids
from .start_planner import extend_planner_data, planner_categories

KIND_ORDER = {value: index for index, value in enumerate(TechItem.Kind.values)}


NO_EVO = "ohne"


def evo_of(item):
    """The item's EVO from ``attributes``, or None (buildings usually have none)."""
    return (item.attributes or {}).get("evo")


def evo_choices() -> list:
    """All EVO values present in the tech tree, sorted.

    Filtered in Python instead of a JSONField lookup so all three databases behave alike.
    """
    values = {(attributes or {}).get("evo") for attributes in TechItem.objects.values_list("attributes", flat=True)}
    return sorted(v for v in values if isinstance(v, (int, float)))


def filter_evo(items, evo: str):
    """Keep items of one EVO (``evo`` as in the GET parameter); ``NO_EVO`` keeps those without one."""
    if not evo:
        return items
    if evo == NO_EVO:
        return [item for item in items if evo_of(item) is None]
    return [item for item in items if str(evo_of(item)) == evo]


def owned_ids(user) -> set[int]:
    return set(OwnedTech.objects.filter(user=user).values_list("item_id", flat=True))


def group_items(items, owned: set[int]) -> list[dict]:
    """Group items by kind, then category, with owned counts for the progress bars."""
    labels = dict(TechItem.Kind.choices)
    groups = []
    for kind, kind_items in groupby(items, key=attrgetter("kind")):
        categories = []
        for category, category_items in groupby(kind_items, key=attrgetter("category")):
            category_items = list(category_items)
            owned_count = sum(item.pk in owned for item in category_items)
            categories.append(
                {
                    "name": category or "Ohne Kategorie",
                    "items": category_items,
                    "owned": owned_count,
                    "percent": round(100 * owned_count / len(category_items)),
                }
            )
        groups.append(
            {
                "kind": kind,
                "label": labels.get(kind, kind),
                "categories": categories,
                "count": sum(len(c["items"]) for c in categories),
                "owned": sum(c["owned"] for c in categories),
            }
        )
    groups.sort(key=lambda group: KIND_ORDER.get(group["kind"], 99))
    return groups


def tech_list(request):
    items = TechItem.objects.exclude(pk__in=hidden_ship_ids())  # ships only as prototypes list them
    kind = request.GET.get("kind")
    if kind in TechItem.Kind.values:
        items = items.filter(kind=kind)
    category = request.GET.get("category")
    if category:
        items = items.filter(category=category)
    query = request.GET.get("q", "").strip()
    if query:
        items = items.filter(Q(name__icontains=query) | Q(description__icontains=query))
    owned = owned_ids(request.user)
    status = request.GET.get("status")
    if status == "vorhanden":
        items = items.filter(pk__in=owned)
    elif status == "fehlt":
        items = items.exclude(pk__in=owned)
    buildable = buildable_ids(owned)
    if status == "baubar":
        items = items.filter(pk__in=buildable)
    items = items.order_by("kind", "category", "name").prefetch_related(
        Prefetch("costs", queryset=Cost.objects.select_related("resource"))
    )
    items = filter_evo(items, request.GET.get("evo", ""))
    categories = (
        TechItem.objects.exclude(category="").order_by("category").values_list("category", flat=True).distinct()
    )
    known = TechItem.objects.filter(is_placeholder=False).count()
    return render(
        request,
        "techtree/tech_list.html",
        {
            "groups": group_items(items, owned),
            "kinds": TechItem.Kind.choices,
            "categories": categories,
            "evos": evo_choices(),
            "no_evo": NO_EVO,
            "owned": owned,
            "buildable": buildable,
            "known_count": known,
            "owned_count": len(owned),
            "owned_percent": round(100 * len(owned) / known) if known else 0,
            "placeholder_count": TechItem.objects.filter(is_placeholder=True).count(),
        },
    )


def _level_costs(item) -> tuple[str, list[dict]]:
    """Costs per level (Kolonisationszentrum) or per unit (Solarplatten get dearer with every one) for the choice on
    the detail page (user, 2026-12-27): number 1 from the stored costs, the others as pasted one step before.
    Returns ("Stufe" or "Nr.", [{"level", "costs": [(name, amount)], "duration", "known"}]); empty if nothing to
    choose."""
    top = item.attributes.get("max_level") or 0
    pasted = item.attributes.get("level_costs") or {}
    if top >= 2:
        label, numbers = "Stufe", list(range(1, top + 1))
    else:
        numbers = sorted({1, *(int(n) for n in pasted if str(n).isdigit())})
        if len(numbers) < 2:
            return "", []
        label = "Nr."
    base = [(c.resource.name, c.amount) for c in item.costs.select_related("resource")]
    levels = []
    for number in numbers:
        entry = pasted.get(str(number))
        if number == 1 and base:
            levels.append({"level": 1, "costs": base, "duration": item.duration, "known": True})
        elif entry:
            costs = list(entry.get("costs", {}).items())
            levels.append({"level": number, "costs": costs, "duration": entry.get("duration", ""), "known": True})
        else:
            levels.append({"level": number, "costs": [], "duration": "", "known": False})
    return label, levels


def tech_detail(request, slug):
    item = get_object_or_404(TechItem, slug=slug)
    level_label, levels = _level_costs(item)
    requirements = Requirement.objects.filter(item=item).select_related("requires").order_by("requires__name")
    unlocks = Requirement.objects.filter(requires=item).select_related("item").order_by("item__name")
    # the same edge may be reported by two pages -> show it once
    requirements = list({r.requires_id: r for r in requirements}.values())
    unlocks = list({r.item_id: r for r in unlocks}.values())
    owned = owned_ids(request.user)
    buildable = buildable_ids(owned)
    return render(
        request,
        "techtree/tech_detail.html",
        {
            "item": item,
            "costs": item.costs.select_related("resource"),
            "level_label": level_label,
            "levels": levels,
            "requirements": requirements,
            "unlocks": unlocks,
            "ancestor_count": len(ancestors(item)),
            "revisions": item.revisions.select_related("paste__submitted_by")[:20],
            "is_owned": item.pk in owned,
            "is_buildable": item.pk in buildable,
            "owned": owned,
            "buildable": buildable,
            "missing_count": sum(r.requires_id not in owned for r in requirements),
        },
    )


@submit_required
@require_POST
def toggle_owned(request, slug):
    item = get_object_or_404(TechItem, slug=slug)
    owned, created = OwnedTech.objects.get_or_create(user=request.user, item=item)
    if not created:
        owned.delete()
    return render(request, "techtree/_owned_button.html", {"item": item, "is_owned": created})


def tech_graph(request):
    focus = None
    if request.GET.get("focus"):
        focus = get_object_or_404(TechItem, slug=request.GET["focus"])
    return render(
        request,
        "techtree/tech_graph.html",
        {"focus": focus, "evos": evo_choices(), "no_evo": NO_EVO, "evo": request.GET.get("evo", "")},
    )


def tech_graph_json(request):
    focus = None
    if request.GET.get("focus"):
        focus = get_object_or_404(TechItem, slug=request.GET["focus"])
    return JsonResponse(graph_json(focus, owned_ids(request.user)))


def _rate_param(value: str) -> float | None:
    """FP per hour from the planner form; accepts "1.234,5" and "1234.5"."""
    text = (value or "").strip().replace(" ", "")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        rate = float(text)
    except ValueError:
        return None
    return rate if rate > 0 else None


def research_duration(total_fp, rate):
    """(hours, finish time) for ``total_fp`` research points at ``rate`` FP per hour."""
    if not total_fp or not rate:
        return None
    hours = total_fp / rate
    return {"hours": hours, "finish": timezone.now() + timedelta(hours=hours)}


def planner(request):
    targets = (
        TechItem.objects.filter(Q(is_placeholder=False) | Q(pk__in=offered_ship_ids()))
        .exclude(pk__in=hidden_ship_ids())
        .order_by("kind", "category", "name")
    )
    target = None
    plan = None
    slug = request.GET.get("ziel")
    if slug:
        target = get_object_or_404(TechItem, slug=slug)
        owned = owned_ids(request.user)
        if request.GET.get("alles"):
            owned = set()
        plan = plan_for(target, owned)
    rate_known = None
    if request.user.is_authenticated:
        from economy.models import PlanetStatus  # optional source; only read here

        rate_known = PlanetStatus.research_rate(request.user)
    rate = _rate_param(request.GET.get("fph", "")) or rate_known
    context = {
        "target_groups": group_items(targets, set()),
        "target": target,
        "plan": plan,
        "rate": rate,
        "rate_known": rate_known,
        "duration": research_duration(plan.total_fp, rate) if plan else None,
    }
    return render(request, "techtree/planner.html", context)


def member_buildings(request):
    """Buildings of the active members: count on all planets (from the building JSON) or a tick
    when only "owned" is known (text copies, manual marks)."""
    marks = (
        OwnedTech.objects.filter(item__kind=TechItem.Kind.BUILDING, user__is_active=True)
        .select_related("item")
        .order_by()
    )
    members = list(
        get_user_model()
        .objects.filter(pk__in=marks.values("user_id"))
        .annotate(counted=Max("owned_tech__counted_at"))
        .order_by("username")
    )
    cells: dict[int, dict[int, OwnedTech]] = {}
    items: dict[int, TechItem] = {}
    for mark in marks:
        cells.setdefault(mark.item_id, {})[mark.user_id] = mark
        items[mark.item_id] = mark.item
    ordered = sorted(items.values(), key=lambda item: (item.category or "~", item.name.lower()))
    rows = [(item, [cells[item.pk].get(member.pk) for member in members]) for item in ordered]
    return render(request, "techtree/member_buildings.html", {"members": members, "rows": rows})


CHANGE_LABELS = {
    "kind": "Art",
    "category": "Kategorie",
    "fp": "FP",
    "duration": "Dauer",
    "costs": "Kosten",
    "requires": "Voraussetzungen",
    "enables": "ermöglicht",
}


def _value_text(value) -> str:
    if value is None or value == "" or value == [] or value == {}:
        return "–"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:,}".replace(",", ".")
    return str(value)


def describe_changes(changes: dict) -> list[str]:
    """Readable German lines for a revision's ``changes`` ({key: {vorher, nachher}})."""
    lines = []
    for key, change in changes.items():
        if not isinstance(change, dict):
            continue
        label = CHANGE_LABELS.get(key) or key.removeprefix("attr_").replace("_", " ")
        before, after = change.get("vorher"), change.get("nachher")
        if isinstance(before, dict) or isinstance(after, dict):
            before, after = before or {}, after or {}
            for name in sorted(set(before) | set(after)):
                if before.get(name) != after.get(name):
                    lines.append(f"{label} {name}: {_value_text(before.get(name))} → {_value_text(after.get(name))}")
        elif isinstance(before, list) or isinstance(after, list):
            added = sorted(set(after or []) - set(before or []))
            removed = sorted(set(before or []) - set(after or []))
            if added:
                lines.append(f"{label} neu: {', '.join(added)}")
            if removed:
                lines.append(f"{label} entfallen: {', '.join(removed)}")
        else:
            lines.append(f"{label}: {_value_text(before)} → {_value_text(after)}")
    return lines


def tech_changes(request):
    """Tech tree changes grouped by the pasted text that caused them, newest first.

    Pastes that only created items are hidden unless ``neu=1``. Decided in Python, not with a
    JSONField lookup, so all three databases behave alike.
    """
    show_new = request.GET.get("neu") == "1"
    latest: dict[int, object] = {}
    with_changes: set[int] = set()
    for paste_id, created_at, changes in TechItemRevision.objects.values_list("paste_id", "created_at", "changes"):
        if latest.get(paste_id) is None or created_at > latest[paste_id]:
            latest[paste_id] = created_at
        if not (changes or {}).get("neu"):
            with_changes.add(paste_id)
    paste_ids = [pk for pk in latest if show_new or pk in with_changes]
    paste_ids.sort(key=lambda pk: (latest[pk], pk), reverse=True)
    page = Paginator(paste_ids, 20).get_page(request.GET.get("page"))

    by_paste: dict[int, list] = {}
    revisions = (
        TechItemRevision.objects.filter(paste_id__in=list(page))
        .select_related("item", "paste__submitted_by")
        .order_by("item__kind", "item__name")
    )
    for revision in revisions:
        by_paste.setdefault(revision.paste_id, []).append(revision)
    groups = []
    for paste_id in page:
        entries = by_paste[paste_id]
        groups.append(
            {
                "paste": entries[0].paste,
                "when": latest[paste_id],
                "new": [r.item for r in entries if r.changes.get("neu")],
                "changed": [(r.item, describe_changes(r.changes)) for r in entries if not r.changes.get("neu")],
            }
        )
    return render(request, "techtree/tech_changes.html", {"groups": groups, "page": page, "show_new": show_new})


START_PLANNER_DATA = Path(__file__).with_name("start_planner.json")


@permission_flag_required("can_use_start_planner", "Kein Zugriff auf den Zielplaner.")
def start_planner(request, version: int = 1):
    """Start planner: building queue and research after a restart until "Kolonie auf felsigen Planeten".

    The simulation runs in the browser (``start-planner.js``) on the game catalogue of 2026-12-10
    in ``start_planner.json``. ``version`` 2: "Zielplaner V2", a copy to experiment with (``start-planner-v2.js``),
    3: "Flexibler Zielplaner", a copy of V2 (``start-planner-flex.js``); both with their own stored values and
    without calendar.
    """
    # the planner's own data plus every research and building of the tech tree (possible targets)
    data = _planner_data()
    planned, players = _planned_player(request)
    snapshot = start_planner_snapshot(planned, data)
    state = PlannerState.objects.filter(user=request.user, player=planned).first()
    context = {
        "planner_data": data,
        # categories for narrowing the choice of the own building list (flexible goal planner only)
        "planner_categories": _planner_data(categories=True) if version == 3 else None,
        "plans_url": reverse("start_planner_plans") if version == 3 else "",
        "snapshot": snapshot,
        "planned": planned,
        "players": players,
        "in_alliance": _in_alliance(planned),
        "planner_state": (
            {"data": _version_data(state.data, version), "updated": _version_stamp(state, version)} if state else None
        ),
        "copy_sources": _settings_sources(request.user, planned),
        "v2": version >= 2,  # the parts that V2 and the flexible planner have (production ratio)
        "version": version,
        "planner_name": PLANNER_NAMES[version],
        "pages_bookmarklet_href": _pages_bookmarklet(request),
    }
    calendar = (
        PlannerCalendar.objects.filter(user=request.user).first() if planned == request.user and version == 1 else None
    )
    if calendar:
        context["calendar_url"] = _calendar_url(request, calendar)
    if snapshot:
        context["snapshot_at"] = parse_datetime(snapshot["at"])
        pasted_at = context["snapshot_at"]
        context["snapshot_queue"] = [
            {"name": q["name"], "finish": pasted_at + timedelta(hours=q["hours"])} for q in snapshot["queue"]
        ]
        running = snapshot.get("research")
        if running and running.get("hours"):
            finish = pasted_at + timedelta(hours=running["hours"])
            context["snapshot_research"] = {"name": running["name"], "finish": finish}
        if snapshot.get("tax"):
            context["snapshot_tax"] = {**snapshot["tax"], "at": parse_datetime(snapshot["tax"]["at"])}
    return render(request, "techtree/start_planner.html", context)


def _planner_data(categories: bool = False) -> dict:
    """The planner's catalogue plus the tech tree, kept in the process cache until the tech tree changes (it was
    read from disk and built from all research and buildings on every page view). With ``categories`` the map
    planner id -> tech tree category instead (flexible goal planner)."""
    from django.core.cache import cache
    from django.db.models import Count

    stamp = TechItem.objects.aggregate(n=Count("pk"), last=Max("last_confirmed"))
    key = "start-planner-data:{}:{}:{}:{}:{}".format(
        stamp["n"],
        stamp["last"].isoformat() if stamp["last"] else "",
        Requirement.objects.count(),
        Cost.objects.count(),
        START_PLANNER_DATA.stat().st_mtime_ns,
    )
    data = cache.get(key)
    if data is None:
        data = extend_planner_data(json.loads(START_PLANNER_DATA.read_text(encoding="utf-8")))
        cache.set(key, data, 3600)
    if categories:
        cats = cache.get(key + ":cats")
        if cats is None:
            cats = planner_categories(json.loads(START_PLANNER_DATA.read_text(encoding="utf-8")))
            cache.set(key + ":cats", cats, 3600)
        return cats
    return data


@permission_flag_required("can_use_start_planner", "Kein Zugriff auf den Zielplaner.")
def start_planner_v2(request):
    """ "Zielplaner V2": the goal planner as a separate copy to experiment with (user, 2026-12-27)."""
    return start_planner(request, version=2)


@permission_flag_required("can_use_start_planner", "Kein Zugriff auf den Zielplaner.")
def start_planner_flex(request):
    """ "Flexibler Zielplaner" (user, 2026-12-28): a further copy, started from Zielplaner V2."""
    return start_planner(request, version=3)


def _pages_bookmarklet(request):
    """Bookmarklet "Planetenübersicht/Gebäude/Forschung/Wirtschaft senden" for the planner, if the site allows
    it and the user may submit."""
    from core.models import SiteSettings
    from ingest.bookmarklet import pages_bookmarklet_href

    if not SiteSettings.load().allow_ingest_bookmarklet or not getattr(request.user, "can_submit", False):
        return ""
    return pages_bookmarklet_href(request)


def _planned_player(request):
    """The member the plan is for: the user, or for admins the member chosen with ``spieler``."""
    planned, players = request.user, None
    if request.user.is_alliance_admin:
        players = get_user_model().objects.filter(is_active=True).order_by("username")
        chosen = request.GET.get("spieler", "")
        if chosen.isdigit() and int(chosen) != request.user.pk:
            planned = get_object_or_404(players, pk=int(chosen))
    return planned, players


def _settings_sources(user, planned):
    """Stored goal plans whose values can be taken over (user, 2026-12-26). For the own plan: the other members'
    plans for themselves (settings and "Jetzt im Spiel") and plans others made for the user (everything). For a plan
    for another member: that member's plan for themselves (everything), so both sides can hand settings over."""
    states = PlannerState.objects.filter(player__is_active=True, user__is_active=True).select_related("player", "user")
    if planned == user:
        own = states.filter(user=F("player")).exclude(player=user).order_by("player__username")
        made = states.filter(player=user).exclude(user=user).order_by("user__username")
        found = [(s, s.player.username, False) for s in own]
        found += [(s, f"Planung von {s.user.username} für dich", True) for s in made]
    else:
        found = [
            (s, f"eigene Planung von {s.player.username}", True) for s in states.filter(user=planned, player=planned)
        ]
    return [
        {"id": s.pk, "name": name, "full": full}
        for s, name, full in found
        if _state_values(s).get("iudb-startplaner-v3")
    ]


def _state_values(state: PlannerState) -> dict:
    """The stored values under their plain keys (a plan for another member stores them with ":<id>")."""
    suffix = "" if state.user_id == state.player_id else f":{state.player_id}"
    out = {}
    for key, value in state.data.items():
        for base in PLANNER_STATE_KEYS:
            if key == base + suffix:
                out[base] = value
    return out


@never_cache
@permission_flag_required("can_use_start_planner", "Kein Zugriff auf den Zielplaner.")
def start_planner_settings_from(request, state_id: int):
    """The values of a stored goal plan, to take them over (button "Einstellungen übernehmen"): a member's plan
    for themselves, or a plan someone made for the user. Which values the page applies it decides itself."""
    state = get_object_or_404(PlannerState, pk=state_id, player__is_active=True)
    if state.user_id != state.player_id and state.player_id != request.user.pk:
        raise Http404
    values = _state_values(state)
    try:
        settings = json.loads(values.get("iudb-startplaner-v3") or "{}")
    except ValueError:
        settings = {}
    if not isinstance(settings, dict) or not settings:
        raise Http404
    return JsonResponse({"name": state.player.username, "settings": settings, "values": values})


PLANNER_STATE_KEYS = (
    "iudb-startplaner-v3",
    "iudb-startplaner-erledigt",
    "iudb-startplaner-fixiert",
    "iudb-startplaner-gesetzt",
)
PLANNER_STATE_MAX = 500_000
# the planner versions (user, 2026-12-27 "Zielplaner V2", 2026-12-28 "Flexibler Zielplaner"): the same values
# under their own key prefix, stored independently in the same row
PLANNER_PREFIX = {1: "iudb-startplaner-", 2: "iudb-startplaner2-", 3: "iudb-startplaner3-"}
PLANNER_NAMES = {1: "Zielplaner", 2: "Zielplaner V2", 3: "Flexibler Zielplaner"}
# where a version without values of its own copies them from, in this order
PLANNER_COPY_FROM = {2: (1,), 3: (2, 1)}


def _version(version) -> int:
    """1, 2 or 3 (older callers pass True for V2)."""
    if version is True:
        return 2
    return version if version in PLANNER_PREFIX else 1


def _version_keys(version: int) -> tuple:
    return tuple(k.replace(PLANNER_PREFIX[1], PLANNER_PREFIX[version], 1) for k in PLANNER_STATE_KEYS)


PLANNER_STATE_KEYS_V2 = _version_keys(2)


def _request_version(request) -> int:
    return {"2": 2, "3": 3}.get(request.GET.get("v"), 1)


def _version_data(data: dict, version) -> dict:
    """The stored values of one planner version. V2 without values of its own starts with a copy of the goal
    planner's values, the flexible planner with those of V2 (or the goal planner's); afterwards all are
    independent."""
    version = _version(version)
    if version == 1:
        others = _version_keys(2) + _version_keys(3)
        return {k: v for k, v in data.items() if not k.startswith(others)}
    own = {k: v for k, v in data.items() if k.startswith(_version_keys(version))}
    if own:
        return own
    for source in PLANNER_COPY_FROM[version]:
        copied = {
            k.replace(PLANNER_PREFIX[source], PLANNER_PREFIX[version], 1): v
            for k, v in data.items()
            if k.startswith(_version_keys(source))
        }
        if copied:
            return copied
    return {}


@never_cache
@permission_flag_required("can_use_start_planner", "Kein Zugriff auf den Zielplaner.")
def start_planner_state(request):
    """The goal planner values stored for the user (for the chosen member): GET returns them (an open
    page on another device asks whether to take them), POST with the "Speichern" button stores them."""
    planned, _ = _planned_player(request)
    version = _request_version(request)
    keys = _version_keys(version)
    if request.method == "POST":
        if len(request.body) > PLANNER_STATE_MAX:
            return JsonResponse({"error": "Zu groß."}, status=413)
        try:
            values = json.loads(request.body).get("data")
        except (ValueError, AttributeError):
            return JsonResponse({"error": "Ungültige Daten."}, status=400)
        if not isinstance(values, dict):
            return JsonResponse({"error": "Ungültige Daten."}, status=400)
        posted = {k: v for k, v in values.items() if isinstance(k, str) and k.startswith(keys) and isinstance(v, str)}
        # the other version's values stay; each version keeps its own time stamp
        state = PlannerState.objects.filter(user=request.user, player=planned).first()
        kept = {
            k: v
            for k, v in (state.data if state else {}).items()
            if not k.startswith(keys) and k != _stamp_key(version)
        }
        stamp = int(timezone.now().timestamp() * 1000)
        data = {**kept, **posted, _stamp_key(version): str(stamp)}
        PlannerState.objects.update_or_create(user=request.user, player=planned, defaults={"data": data})
        return JsonResponse({"updated": stamp})
    state = PlannerState.objects.filter(user=request.user, player=planned).first()
    if state is None:
        return JsonResponse({"updated": 0, "data": {}})
    return JsonResponse({"updated": _version_stamp(state, version), "data": _version_data(state.data, version)})


SAVED_PLAN_MAX = 200_000


def _saved_plan_json(plan: SavedPlan, user) -> dict:
    return {
        "id": plan.pk,
        "title": plan.title,
        "kind": plan.kind,
        "owner": plan.owner.username if plan.owner else "gelöscht",
        "mine": plan.owner_id == user.pk,
        "at": timezone.localtime(plan.updated_at).strftime("%d.%m.%Y %H:%M"),
        "data": plan.data,
    }


def _clean_plan_data(kind: str, data) -> dict | None:
    """Keep only what the kind saves: ``rows``, ``between``, ``base`` and ``tl`` (the flow with its times) for a
    list, ``settings`` (text values) and ``p0`` (starting values) for settings, both for a project. None when the
    data does not fit."""
    if not isinstance(data, dict):
        return None
    out = {}
    if kind != SavedPlan.Kind.SETTINGS:
        rows = data.get("rows")
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            return None
        out["rows"] = rows
        out["between"] = data.get("between") is not False
        # building counts when it was saved (absolute numbers in "Normal")
        base = data.get("base")
        if isinstance(base, dict):
            out["base"] = {
                k: v for k, v in base.items() if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool)
            }
        # the flow with its times for "Normal" (user, 2026-12-29), steps with plain values only
        tl = data.get("tl")
        if isinstance(tl, list) and len(tl) <= 5000 and all(isinstance(e, dict) for e in tl):
            plain = (str, bool, int, float)
            out["tl"] = [{k: v for k, v in e.items() if isinstance(k, str) and isinstance(v, plain)} for e in tl]
    if kind != SavedPlan.Kind.LIST:
        values = data.get("settings")
        if not isinstance(values, dict):
            return None
        out["settings"] = {
            k: v for k, v in values.items() if isinstance(k, str) and isinstance(v, (str, bool, int, float))
        }
        # starting values of the computation (tax, steel, water)
        p0 = data.get("p0")
        if isinstance(p0, dict):
            keys = {"tax", "steel", "water"}
            out["p0"] = {k: v for k, v in p0.items() if k in keys and isinstance(v, (str, int, float))}
    return out


@never_cache
@permission_flag_required("can_use_start_planner", "Kein Zugriff auf den Zielplaner.")
def start_planner_plans(request):
    """Saved plans of the flexible goal planner, shared by everyone with goal planner access (user, 2026-12-28):
    GET lists them with owner, title and time; POST saves one under a title (the owner's plan of that title is
    overwritten, another member's stays). Saving needs the right to add data (guests only load)."""
    if request.method == "POST":
        if not request.user.can_submit:
            return JsonResponse({"error": "Als Gast kannst du Planungen nur laden."}, status=403)
        if len(request.body) > SAVED_PLAN_MAX:
            return JsonResponse({"error": "Zu groß."}, status=413)
        try:
            posted = json.loads(request.body)
            title = str(posted.get("title") or "").strip()[:60]
            kind = posted.get("kind")
        except (ValueError, AttributeError):
            return JsonResponse({"error": "Ungültige Daten."}, status=400)
        if not title:
            return JsonResponse({"error": "Bitte einen Titel eintragen."}, status=400)
        if kind not in SavedPlan.Kind.values:
            return JsonResponse({"error": "Ungültige Art."}, status=400)
        data = _clean_plan_data(kind, posted.get("data"))
        if data is None:
            return JsonResponse({"error": "Ungültige Daten."}, status=400)
        plan, _ = SavedPlan.objects.update_or_create(
            owner=request.user, title=title, defaults={"kind": kind, "data": data}
        )
        return JsonResponse({"plan": _saved_plan_json(plan, request.user)})
    plans = SavedPlan.objects.select_related("owner")
    return JsonResponse({"plans": [_saved_plan_json(p, request.user) for p in plans]})


@require_POST
@permission_flag_required("can_use_start_planner", "Kein Zugriff auf den Zielplaner.")
def start_planner_plan_delete(request, plan_id: int):
    """Delete a saved plan: only its owner may (user, 2026-12-28)."""
    plan = get_object_or_404(SavedPlan, pk=plan_id)
    if plan.owner_id != request.user.pk:
        return JsonResponse({"error": "Nur der Ersteller kann diese Planung löschen."}, status=403)
    plan.delete()
    return JsonResponse({"deleted": plan_id})


PLANNER_RESULT_MAX = 8_000_000


@never_cache
@permission_flag_required("can_use_start_planner", "Kein Zugriff auf den Zielplaner.")
def start_planner_result(request):
    """The last computed plan (user, 2026-12-27: load quickly): GET with ``key`` returns it when it was computed
    from the same inputs (204 otherwise), POST stores a newly computed one. One per member's plan and version."""
    planned, _ = _planned_player(request)
    version = _request_version(request)
    if request.method == "POST":
        if len(request.body) > PLANNER_RESULT_MAX:
            return JsonResponse({"error": "Zu groß."}, status=413)
        try:
            posted = json.loads(request.body)
            key, result = posted.get("key"), posted.get("r")
        except (ValueError, AttributeError):
            return JsonResponse({"error": "Ungültige Daten."}, status=400)
        if not isinstance(key, str) or not 0 < len(key) <= 64 or not isinstance(result, dict):
            return JsonResponse({"error": "Ungültige Daten."}, status=400)
        packed = base64.b64encode(zlib.compress(json.dumps(result, separators=(",", ":")).encode(), 6)).decode()
        PlannerResult.objects.update_or_create(
            user=request.user, player=planned, version=version, defaults={"key": key, "data": packed}
        )
        return JsonResponse({"ok": True})
    stored = PlannerResult.objects.filter(user=request.user, player=planned, version=version).first()
    if stored is None or stored.key != request.GET.get("key", ""):
        return HttpResponse(status=204)
    try:
        text = zlib.decompress(base64.b64decode(stored.data)).decode()
    except (ValueError, zlib.error):
        return HttpResponse(status=204)
    return HttpResponse('{"r":' + text + "}", content_type="application/json")


def _stamp_key(version) -> str:
    return PLANNER_PREFIX[_version(version)] + "stand"


def _version_stamp(state: PlannerState, version) -> int:
    """When this version was saved last (older rows: the row's time)."""
    try:
        return int(state.data.get(_stamp_key(version)) or state.updated_at.timestamp() * 1000)
    except ValueError:
        return int(state.updated_at.timestamp() * 1000)


CALENDAR_MAX_EVENTS = 500
CALENDAR_KINDS = {"bau", "forschung", "steuer", "regler", "bfm", "fertig", "baufertig", "leer"}


def _calendar_url(request, calendar: PlannerCalendar) -> str:
    """Feed address for calendar apps (webcal:// opens the subscription dialog on the iPhone)."""
    url = request.build_absolute_uri(reverse("start_planner_calendar_feed", args=[calendar.token]))
    return "webcal://" + url.split("://", 1)[1]


def _own_calendar(user) -> PlannerCalendar:
    calendar = PlannerCalendar.objects.filter(user=user).first()
    if calendar is None:
        calendar = PlannerCalendar.objects.create(user=user, token=secrets.token_urlsafe(32))
    return calendar


@never_cache
@require_POST
@permission_flag_required("can_use_start_planner", "Kein Zugriff auf den Zielplaner.")
def start_planner_calendar(request):
    """The planner page uploads the upcoming steps of the member's own plan (computed in the browser);
    answers with the feed address."""
    if len(request.body) > PLANNER_STATE_MAX:
        return JsonResponse({"error": "Zu groß."}, status=413)
    try:
        raw = json.loads(request.body).get("events")
    except (ValueError, AttributeError):
        return JsonResponse({"error": "Ungültige Daten."}, status=400)
    if not isinstance(raw, list):
        return JsonResponse({"error": "Ungültige Daten."}, status=400)
    events = []
    for item in raw[:CALENDAR_MAX_EVENTS]:
        if not isinstance(item, dict) or item.get("k") not in CALENDAR_KINDS:
            continue
        when = parse_datetime(str(item.get("t", "")))
        text = str(item.get("n", ""))[:200]
        if when is None or timezone.is_naive(when) or not text:
            continue
        events.append({"t": when.isoformat(), "k": item["k"], "n": text})
    calendar = _own_calendar(request.user)
    calendar.events = events
    calendar.save(update_fields=["events", "updated_at"])
    return JsonResponse({"url": _calendar_url(request, calendar), "count": len(events)})


@require_POST
@permission_flag_required("can_use_start_planner", "Kein Zugriff auf den Zielplaner.")
def start_planner_calendar_reset(request):
    """A new secret address: the old subscription stops working."""
    calendar = _own_calendar(request.user)
    calendar.token = secrets.token_urlsafe(32)
    calendar.save(update_fields=["token", "updated_at"])
    return JsonResponse({"url": _calendar_url(request, calendar)})


def _ics_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _ics_fold(line: str) -> str:
    """Lines of at most 75 octets (RFC 5545), continued with a leading space."""
    out, current = [], ""
    for char in line:
        if len((current + char).encode("utf-8")) > 75:
            out.append(current)
            current = " " + char
        else:
            current += char
    out.append(current)
    return "\r\n".join(out)


@login_not_required
def start_planner_calendar_feed(request, token):
    """The calendar subscription: no login (calendar apps cannot log in), the secret token instead."""
    calendar = PlannerCalendar.objects.select_related("user").filter(token=token).first()
    if calendar is None or not calendar.user.is_active or not calendar.user.has_perm_flag("can_use_start_planner"):
        raise Http404
    stamp = timezone.now().strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//iudb//Zielplaner//DE",
        "CALSCALE:GREGORIAN",
        "X-WR-CALNAME:Zielplaner",
        "REFRESH-INTERVAL;VALUE=DURATION:PT15M",
        "X-PUBLISHED-TTL:PT15M",
    ]
    for event in calendar.events:
        when = parse_datetime(event["t"])
        if when is None:
            continue
        start = when.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
        uid = hashlib.sha1(f"{event['k']}|{event['n']}|{event['t']}".encode()).hexdigest()
        summary = _ics_text(event["n"])
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}@iudb",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{start}",
            "DURATION:PT5M",
            f"SUMMARY:{summary}",
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{summary}",
            "TRIGGER:PT0S",
            "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    body = "\r\n".join(_ics_fold(line) for line in lines) + "\r\n"
    response = HttpResponse(body, content_type="text/calendar; charset=utf-8")
    response["Cache-Control"] = "no-cache"
    return response


def _in_alliance(user) -> bool | None:
    """Whether the member is in an alliance in the game, as far as the universe data knows (galaxy and
    ranking pages); None when the player is unknown. Looked up by name, without importing the app."""
    player_model = apps.get_model("universe", "Player")
    player = player_model.objects.filter(name__iexact=user.username).first()
    return None if player is None else player.alliance_id is not None


SNAPSHOT_RESOURCES = {
    "eisen": "eisen",
    "stahl": "stahl",
    "chemie": "chemie",
    "eis": "eis",
    "wasser": "wasser",
    "energie": "energie",
    "vv4a": "vv4a",
}


def _hours_until_finished(entry: dict, pasted_at) -> float:
    """Hours from the paste until a queued building is finished. The clock time shown by the game
    ("Fertig um 01:55 Uhr (23.12.2026)", local time) wins over the remaining time, which counts from
    the moment of copying, not of pasting. Without a date the building finishes on the paste day, or
    the next day if that clock time has already passed."""
    finish = entry.get("finish")
    if not finish:
        return entry["remaining_seconds"] / 3600
    hour, minute, day, month, year = finish
    local = timezone.localtime(pasted_at)
    try:
        if day:
            when = local.replace(year=year, month=month, day=day, hour=hour, minute=minute, second=0, microsecond=0)
        else:
            when = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
            # the copy may be older than the paste: the remaining time tells which day is meant
            expected = local + timedelta(seconds=entry["remaining_seconds"])
            while when < expected - timedelta(hours=12):
                when += timedelta(days=1)
    except ValueError:
        return entry["remaining_seconds"] / 3600
    return (when - pasted_at).total_seconds() / 3600


def _local_dt(pasted_at, year, month, day, hour, minute, second=0):
    """A clock time shown by the game (local time) as an aware datetime; None if it is no date."""
    try:
        return timezone.localtime(pasted_at).replace(
            year=year, month=month, day=day, hour=hour, minute=minute, second=second, microsecond=0
        )
    except ValueError:
        return None


def _overview_finish(entry: dict, pasted_at):
    """Finishing time of an "AUSBAUSTATUS" entry ("Fertig um 23.12., 09:55 Uhr"); without a year the
    one of the paste, or the next one for a date that would lie far in the past (turn of the year)."""
    day, month, year, hour, minute = entry["finish"]
    local = timezone.localtime(pasted_at)
    when = _local_dt(pasted_at, year or local.year, month, day, hour, minute)
    if when and not year and when < local - timedelta(days=180):
        when = _local_dt(pasted_at, local.year + 1, month, day, hour, minute)
    return when or pasted_at + timedelta(seconds=entry["remaining_seconds"])


def _newest_home_page(user):
    """The member's newest pasted home page (sidebar with "AUSBAUSTATUS" or "FORSCHUNGSSTATUS")."""
    # the home page is usually stored as "planet_status", but any of the newest pastes may hold it
    for paste in (
        Paste.objects.filter(submitted_by=user).exclude(parser_key="building_info").order_by("-submitted_at")[:10]
    ):
        text = paste.raw_text
        if "AUSBAUSTATUS" in text or "FORSCHUNGSSTATUS" in text:
            return paste, text
    return None, ""


def _snapshot_tax(user, planet_name: str) -> dict | None:
    """Tax of the planet from the member's newest economy page (user, 2026-12-30). Its table lists every
    own planet, so any economy page serves; the row is found by the planet's name, or is the only row."""
    for paste in Paste.objects.filter(submitted_by=user, parser_key="economy_overview").order_by("-submitted_at")[:5]:
        rows = (parse_economy(paste.raw_text) or {}).get("planets") or []
        row = next((r for r in rows if planet_name and r["name"].lower() == planet_name.lower()), None)
        if row is None and len(rows) == 1:
            row = rows[0]
        if row:
            return {"value": row["tax"], "at": paste.submitted_at.isoformat(), "planet": row["name"]}
    return None


def _snapshot_storage(storage: dict) -> dict | None:
    """Storage places from the sidebar ("LAGER"): Chemie, Eis/Wasser (each), Energie."""
    names = {"chemie": ["chemie"], "eis/wasser": ["eis", "wasser"], "energie": ["energie"]}
    result = {}
    for name, value in storage.items():
        for key in names.get(name.lower(), []):
            if value is not None:
                result[key] = value
    return result or None


# the stores of the start planners (STORES in start-planner*.js) by their names in the game
PLANNER_STORES = {"chemielager": "chemielager", "energielager": "energielager", "eis- & wasserlager": "eis_wasserlager"}


def start_planner_snapshot(user, data: dict) -> dict | None:
    """The member's planet as the start planner can continue from it.

    Building counts come from the newest pasted buildings page. Queue, sidebar (resources,
    population, satisfaction, credits) and the running research come from whichever is newer: that
    page or the home page ("AUSBAUSTATUS" with finishing dates, "FORSCHUNGSSTATUS" with the expected
    end of the research). Owned research comes from the research overview. Names are mapped to the
    planner's ids; buildings and research the planner does not know are left out."""
    paste = Paste.objects.filter(submitted_by=user, parser_key="building_info").order_by("-submitted_at").first()
    if paste is None:
        return None
    text = paste.raw_text
    # names as the game shows them; "aka" holds older names of the same building
    buildings = {n.lower(): b["id"] for b in data["B"] for n in [b["n"], *b.get("aka", [])]}
    # the stores are added by the planners themselves (STORES in start-planner*.js), not by the data
    # (user, 2026-12-30: a queued Energielager came without id, V1/V2 then planned it once more)
    for name, store_id in PLANNER_STORES.items():
        buildings.setdefault(name, store_id)
    research = {r["n"].lower(): r["id"] for r in data["R"]}
    counts = {}
    for record in BuildingInfoParser().parse(text).records:
        planner_id = buildings.get(record.data["name"].lower())
        if planner_id:
            counts[planner_id] = record.data["attributes"].get("owned_count", 0)

    def built(name):
        planner_id = buildings.get(name.lower())
        if planner_id:
            counts[planner_id] = counts.get(planner_id, 0) + 1

    status = parse_status(text) or {}
    planet = (status.get("galaxy"), status.get("system"), status.get("position"))
    entries = parse_build_queue(text)
    pasted = paste.submitted_at
    # when the buildings page was copied: a finishing clock time minus its remaining time
    copied_at = next(
        (
            pasted + timedelta(hours=_hours_until_finished(e, pasted), seconds=-e["remaining_seconds"])
            for e in entries
            if e.get("finish")
        ),
        pasted,
    )
    copied_at = min(copied_at, pasted)
    finishes = [(e, pasted + timedelta(hours=_hours_until_finished(e, pasted))) for e in entries]

    home, home_text = _newest_home_page(user)
    home_queues = parse_build_status(home_text) if home else {}
    home_queue = home_queues.get(planet) or (next(iter(home_queues.values())) if len(home_queues) == 1 else None)
    at = pasted
    queue = []
    # a newer home page without a building queue (nothing being built) counts too, if it is this planet's
    # (user, 2026-12-28: the newest page was not taken)
    if home and home_queue is None and not home_queues:
        home_status = parse_status(home_text) or {}
        if (home_status.get("galaxy"), home_status.get("system"), home_status.get("position")) == planet:
            home_queue = []
    if home and home.submitted_at > pasted and home_queue is not None:
        # the home page is newer: its queue and sidebar; what the buildings page had queued and is
        # finished by then counts as built
        at = home.submitted_at
        status = parse_status(home_text) or status
        for entry, finish in finishes:
            if finish <= at:
                built(entry["name"])
        for entry in home_queue:
            hours = (_overview_finish(entry, at) - at).total_seconds() / 3600
            if hours <= 0:
                built(entry["name"])
            else:
                queue.append(
                    {"id": buildings.get(entry["name"].lower()), "name": entry["name"], "hours": round(hours, 4)}
                )
    else:
        for entry, finish in finishes:
            hours = (finish - pasted).total_seconds() / 3600
            if hours <= 0:
                built(entry["name"])  # finished between copying and pasting
            else:
                queue.append(
                    {"id": buildings.get(entry["name"].lower()), "name": entry["name"], "hours": round(hours, 4)}
                )

    stock, rates = {}, {}
    for name, value in (status.get("resources") or {}).items():
        key = SNAPSHOT_RESOURCES.get(name.lower())
        if key and value.get("amount") is not None:
            stock[key] = value["amount"]
        # steel and water: 0/h means the conversion slider is at 0 %; the others: the flexible planner matches its
        # production to them (bonuses it does not model)
        if key in ("stahl", "wasser", "eisen", "chemie", "eis", "energie") and value.get("per_hour") is not None:
            rates[key] = value["per_hour"]
    credits = (status.get("resources") or {}).get("Credits", {}).get("amount")
    credits_rate = (status.get("resources") or {}).get("Credits", {}).get("per_hour")
    # ice density of the planet ("Eis 99,31% Eisdichte"); the planners scale the ice production of buildings
    # with it (user, 2027-01-02). A phone copy can show a digit in front ("172,95%"): not used then
    ice_density = (status.get("resources") or {}).get("Eis", {}).get("percent")
    if ice_density is not None and not 0 < ice_density <= 100:
        ice_density = None
    population = status.get("population") or {}
    owned = OwnedTech.objects.filter(user=user, item__kind=TechItem.Kind.RESEARCH).values_list("item__name", flat=True)
    done = set(research[name.lower()] for name in owned if name.lower() in research)

    running = None
    home_research = parse_research_status(home_text) if home else None
    sidebar = status.get("research")
    if home_research and (home.submitted_at >= pasted or not sidebar or sidebar["name"] == home_research["name"]):
        # the home page names the expected end of the research
        current = home_research
        left = max(0.0, (current["fp_total"] or 0) - (current["fp_done"] or 0))
        running = {"id": research.get(current["name"].lower()), "name": current["name"], "left": left}
        end = _local_dt(home.submitted_at, *current["finish"]) if current["finish"] else None
        if end is None and current["fp_per_hour"]:
            end = home.submitted_at + timedelta(hours=left / current["fp_per_hour"])
        if end is not None:
            running["hours"] = round((end - at).total_seconds() / 3600, 4)
    elif sidebar and sidebar.get("fp_total") is not None:
        left = max(0.0, (sidebar["fp_total"] or 0) - (sidebar["fp_done"] or 0))
        running = {"id": research.get(sidebar["name"].lower()), "name": sidebar["name"], "left": left}
        # finished when the game's own FP/h have done the rest, counted from the copy
        if status.get("fp_per_hour"):
            running["hours"] = round(left / status["fp_per_hour"] - (at - copied_at).total_seconds() / 3600, 4)
    if running and running.get("hours") is not None and running["hours"] <= 0:
        if running["id"]:
            done.add(running["id"])
        running = None

    total = population.get("total")
    planet_name = status.get("homeworld_name") or status.get("active_planet_name") or ""
    return {
        "at": at.isoformat(),
        "planet": planet_name,
        # tax rate from the economy page; the planners use it for "Jetzt im Spiel" when newer than a hand entry
        "tax": _snapshot_tax(user, planet_name),
        "counts": counts,
        "queue": queue,
        "st": stock,
        "rates": rates,
        "iceDensity": ice_density,
        "credits": credits,
        "pop": total,
        "cap": population.get("max"),
        "used": total - population["free"] if total is not None and population.get("free") is not None else None,
        "sat": status.get("satisfaction"),
        # the game's own rates: the planner corrects its satisfaction model and the tax with them
        "satRate": status.get("satisfaction_per_hour"),
        "creditsRate": credits_rate,
        "storage": _snapshot_storage(status.get("storage") or {}),
        "done": sorted(done),
        "research": running,
    }


def tech_transfer(request):
    """Techtree → Sichern: export as JSON for everyone, import for admins (user, 2026-12-30)."""
    from .transfer import ImportError_, import_tree

    result = error = None
    if request.method == "POST":
        if not request.user.is_alliance_admin:
            raise PermissionDenied("Nur für Admins.")
        upload = request.FILES.get("datei")
        if upload is None:
            error = "Bitte eine Sicherungsdatei auswählen."
        elif upload.size > 20 * 1024 * 1024:
            error = "Die Datei ist zu groß (höchstens 20 MB)."
        else:
            try:
                data = json.loads(upload.read().decode("utf-8-sig"))
                result = import_tree(data, overwrite=request.POST.get("ueberschreiben") == "1")
            except (UnicodeDecodeError, json.JSONDecodeError):
                error = "Die Datei ist kein gültiges JSON."
            except ImportError_ as exc:
                error = str(exc)
            else:
                AuditEvent.log(
                    request,
                    "techtree.imported",
                    f"Techtree importiert: {result['created']} neu, {result['updated']} aktualisiert",
                    result,
                )
    return render(
        request,
        "techtree/tech_transfer.html",
        {"result": result, "error": error, "count": TechItem.objects.count()},
    )


def tech_export(request):
    from .transfer import export_tree

    data = export_tree()
    response = HttpResponse(
        json.dumps(data, ensure_ascii=False, indent=1), content_type="application/json; charset=utf-8"
    )
    name = f"iudb-techtree-{timezone.localdate():%Y-%m-%d}.json"
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response
