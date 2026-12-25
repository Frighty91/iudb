"""Krieg page: Spielerübersicht (players by diplomacy: war first, then the enemy and the friend list, both kept
in dialogs), Kriegsstatistiken; Administration → Krieg."""

import re

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import permission_flag_required
from core.models import SiteSettings
from universe.models import Occupation, Player

from .forms import WarSettingsForm
from .models import EnemyPlayer, FriendPlayer, War, WarSettings

# order of the tables; the key is Alliance.status_for(), "enemy" or "friend" for the two lists
GROUPS = [
    ("war", "Krieg"),
    ("enemy", "Feinde"),
    ("friend", "Freunde"),
    ("", "Neutral"),
    ("nap", "Nichtangriffspakt"),
    ("ally", "Bündnis"),
    ("own", "Eigene Allianz"),
]
OPEN_GROUPS = {"war", "enemy"}

# the player lists kept by hand: URL key -> (model, title, one entry, group in the overview)
LISTS = {
    "feinde": (EnemyPlayer, "Feindesliste", "Feind", "enemy"),
    "freunde": (FriendPlayer, "Freundesliste", "Freund", "friend"),
}


def visibility_bounds(raw: str):
    """(start, end) as (galaxy, system) pairs from "3:84 bis 3:110", or None."""
    m = re.match(r"^\s*(\d+):(\d+)\s*bis\s*(\d+):(\d+)\s*$", str(raw or ""))
    if not m:
        return None
    start, end = (int(m.group(1)), int(m.group(2))), (int(m.group(3)), int(m.group(4)))
    return min(start, end), max(start, end)


def in_bounds(planet, bounds) -> bool:
    return bounds[0] <= (planet.galaxy, planet.system) <= bounds[1]


def player_overview(request):
    site = SiteSettings.load()
    own_tag = site.alliance_tag
    query = (request.GET.get("q") or "").strip()
    # alliance filter like in the player picker: "" all, "-" without alliance, else a tag
    only = (request.GET.get("allianz") or "").strip()
    bounds = visibility_bounds(request.user.effective_visibility_range)
    visible_only = request.GET.get("sichtbar") == "1" and bounds is not None
    enemy_ids = set(EnemyPlayer.objects.values_list("player_id", flat=True))
    friend_ids = set(FriendPlayer.objects.values_list("player_id", flat=True))

    occupations = Occupation.objects.filter(owner__isnull=False).select_related("planet", "owner__alliance")
    if query:
        occupations = occupations.filter(owner__name__icontains=query)
    if only == "-":
        occupations = occupations.filter(owner__alliance__isnull=True)
    elif only:
        occupations = occupations.filter(owner__alliance__tag__iexact=only)
    rows = {}
    for occ in occupations.order_by("planet__galaxy", "planet__system", "planet__position"):
        if visible_only and not in_bounds(occ.planet, bounds):
            continue
        row = rows.setdefault(occ.owner_id, {"player": occ.owner, "planets": []})
        row["planets"].append({"planet": occ.planet, "points": occ.points, "name": occ.planet_name})
    if not visible_only:
        # listed players without known planets still belong in their table
        enemies = Player.objects.filter(pk__in=(enemy_ids | friend_ids) - set(rows)).select_related("alliance")
        if query:
            enemies = enemies.filter(name__icontains=query)
        if only == "-":
            enemies = enemies.filter(alliance__isnull=True)
        elif only:
            enemies = enemies.filter(alliance__tag__iexact=only)
        for player in enemies:
            rows[player.pk] = {"player": player, "planets": []}

    grouped = {key: [] for key, _ in GROUPS}
    for row in rows.values():
        player = row["player"]
        status = player.alliance.status_for(own_tag) if player.alliance else ""
        if player.pk in enemy_ids and status != "own":
            status = "enemy"
        elif player.pk in friend_ids and status != "own":
            status = "friend"
        row["total"] = sum(p["points"] or 0 for p in row["planets"])
        row["spy"] = None  # last spy report: needs the spy report parser (not there yet)
        grouped.setdefault(status, []).append(row)
    groups = []
    for key, label in GROUPS:
        entries = sorted(grouped.get(key, []), key=lambda r: r["player"].name.lower())
        groups.append({"key": key, "label": label, "rows": entries, "open": key in OPEN_GROUPS or bool(query or only)})
    can_edit = request.user.can_war
    return render(
        request,
        "war/player_overview.html",
        {
            "groups": groups,
            "query": query,
            "visible_only": visible_only,
            "has_visibility": bounds is not None,
            "war_settings": WarSettings.load(),
            "lists": [
                {
                    "key": key,
                    "title": title,
                    "entries": model.objects.select_related("player__alliance", "added_by"),
                    "open": request.GET.get("liste") == key,
                }
                for key, (model, title, _, _) in LISTS.items()
            ],
            "can_edit": can_edit,
            "player_names": _addable_names() if can_edit else [],
            "search_names": _ranking_names(),
            "alliance_tags": sorted({row[1] for row in _ranking_names() if row[1]}, key=str.lower),
            "only": only,
        },
    )


def _ranking_names(players=None):
    """[name, alliance tag, points] in ranking order (rank, then points)."""
    players = players if players is not None else Player.objects.select_related("alliance")
    rows = sorted(players, key=lambda p: (p.rank or 10**9, -(p.points or 0), p.name.lower()))
    return [[p.name, p.alliance.tag if p.alliance else "", p.points or 0] for p in rows]


def _addable_names():
    """Players for the picker, in ranking order (rank, then points), without the own alliance:
    [name, alliance tag, points]."""
    players = Player.objects.filter(enemy_mark__isnull=True, friend_mark__isnull=True).select_related("alliance")
    own_tag = SiteSettings.load().alliance_tag
    if own_tag:  # the own alliance never goes on these lists
        players = players.exclude(alliance__tag__iexact=own_tag)
    return _ranking_names(players)


def _back_to(key):
    return redirect(reverse("player_overview") + f"?liste={key}")


# the three tables of the statistics; filled from battle reports once iudb reads them
STAT_TABLES = [("ships", "Zerstörte Schiffe"), ("resources", "Geklaute Ressourcen"), ("buildings", "Zerstörte Gebäude")]


def war_statistics(request):
    """Without a choice the totals over everything; with a war only its time (start to end, or now) and its
    alliance. The rows come from battle reports once iudb reads them."""
    own_tag = SiteSettings.load().alliance_tag
    wars = list(War.objects.select_related("alliance"))
    choices = [(str(w.pk), w.label(own_tag)) for w in wars]
    selected = next((w for w in wars if str(w.pk) == request.GET.get("krieg")), None)
    tables = [{"key": key, "label": label, "rows": []} for key, label in STAT_TABLES]
    return render(
        request,
        "war/statistics.html",
        {
            "tables": tables,
            "war_choices": choices,
            "selected": selected,
            "selected_label": selected.label(own_tag) if selected else "",
        },
    )


def player_list_add(request, key):
    """Enemy and friend list live in dialogs of the player overview; adding needs the war functions right."""
    if key not in LISTS:
        raise Http404
    model, title, entry, _ = LISTS[key]
    if request.method != "POST":
        return _back_to(key)
    if not request.user.can_war:
        messages.error(request, "Keine Berechtigung für Kriegsfunktionen.")
        return _back_to(key)
    # a player from the ranking list (user, 2026-12-25: the ranking is complete, no free text)
    name = " ".join((request.POST.get("name") or "").split())
    player = Player.objects.filter(name__iexact=name).first() if name else None
    own_tag = SiteSettings.load().alliance_tag
    if player is None:
        text = f"„{name}“ steht nicht in der Rangliste." if name else "Bitte einen Spieler aus der Rangliste wählen."
        messages.error(request, text)
    elif own_tag and player.alliance and player.alliance.tag.lower() == own_tag.lower():
        messages.error(request, f"{player.name} gehört zur eigenen Allianz.")
    elif EnemyPlayer.objects.filter(player=player).exists() or FriendPlayer.objects.filter(player=player).exists():
        where = "Feindesliste" if EnemyPlayer.objects.filter(player=player).exists() else "Freundesliste"
        messages.info(request, f"{player.name} steht schon auf der {where}.")
    else:
        model.objects.create(player=player, added_by=request.user)
        AuditEvent.log(request, f"war.{LISTS[key][3]}_added", f"{player.name} als {entry} eingetragen")
        messages.success(request, f"{player.name} als {entry} eingetragen.")
    return _back_to(key)


@require_POST
@permission_flag_required("can_war", "Keine Berechtigung für Kriegsfunktionen.")
def player_list_remove(request, key, pk):
    if key not in LISTS:
        raise Http404
    model, title, _, group = LISTS[key]
    mark = get_object_or_404(model.objects.select_related("player"), pk=pk)
    name = mark.player.name
    mark.delete()
    AuditEvent.log(request, f"war.{group}_removed", f"{name} von der {title} entfernt")
    messages.success(request, f"{name} von der {title} entfernt.")
    return _back_to(key)


@permission_flag_required("can_war", "Keine Berechtigung für Kriegsfunktionen.")
def war_settings(request):
    """Administration → Krieg: colours of the spy report age and the wars (direction, start, end)."""
    settings_obj = WarSettings.load()
    own_tag = SiteSettings.load().alliance_tag
    if request.method == "POST" and request.POST.get("war"):
        war = get_object_or_404(War.objects.select_related("alliance"), pk=request.POST["war"])
        if request.POST.get("delete") == "1":
            AuditEvent.log(request, "war.deleted", f"Krieg {war.label(own_tag)} gelöscht")
            war.delete()
            messages.success(request, "Krieg gelöscht.")
            return redirect("war_settings")
        direction = request.POST.get("direction", "")
        started = parse_datetime(request.POST.get("started_at") or "")
        ended_raw = (request.POST.get("ended_at") or "").strip()
        ended = parse_datetime(ended_raw) if ended_raw else None
        if direction not in War.Direction.values or started is None or (ended_raw and ended is None):
            messages.error(request, "Ungültige Angaben zum Krieg.")
            return redirect("war_settings")
        tz = timezone.get_current_timezone()
        war.direction = direction
        war.started_at = timezone.make_aware(started, tz) if timezone.is_naive(started) else started
        war.ended_at = (timezone.make_aware(ended, tz) if timezone.is_naive(ended) else ended) if ended else None
        if war.ended_at and war.ended_at < war.started_at:
            messages.error(request, "Das Ende liegt vor dem Beginn.")
            return redirect("war_settings")
        war.save()
        AuditEvent.log(request, "war.changed", f"Krieg geändert: {war.label(own_tag)}")
        messages.success(request, f"Krieg {war.label(own_tag)} gespeichert.")
        return redirect("war_settings")
    form = WarSettingsForm(request.POST or None, instance=settings_obj)
    wars = [{"war": w, "label": w.label(own_tag)} for w in War.objects.select_related("alliance")]
    if request.method == "POST" and form.is_valid():
        form.save()
        AuditEvent.log(
            request,
            "war.settings",
            f"Spionage grün bis {settings_obj.spy_green_hours} h, gelb bis {settings_obj.spy_yellow_hours} h",
        )
        messages.success(request, "Kriegseinstellungen gespeichert.")
        return redirect("war_settings")
    return render(
        request,
        "war/settings.html",
        {"form": form, "wars": wars, "directions": War.Direction.choices, "own_tag": own_tag},
    )
