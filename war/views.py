"""Spielerübersicht: players by diplomacy (war first, then the enemy list), their planets and points;
the enemy list; Administration → Krieg."""

import re

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import permission_flag_required
from core.models import SiteSettings
from universe.models import Occupation, Player

from .forms import WarSettingsForm
from .models import EnemyPlayer, WarSettings

# order of the tables; the key is Alliance.status_for() or "enemy" for the enemy list
GROUPS = [
    ("war", "Krieg"),
    ("enemy", "Feinde"),
    ("", "Neutral"),
    ("nap", "Nichtangriffspakt"),
    ("ally", "Bündnis"),
    ("own", "Eigene Allianz"),
]
OPEN_GROUPS = {"war", "enemy"}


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
    bounds = visibility_bounds(request.user.effective_visibility_range)
    visible_only = request.GET.get("sichtbar") == "1" and bounds is not None
    enemy_ids = set(EnemyPlayer.objects.values_list("player_id", flat=True))

    occupations = Occupation.objects.filter(owner__isnull=False).select_related("planet", "owner__alliance")
    if query:
        occupations = occupations.filter(owner__name__icontains=query)
    rows = {}
    for occ in occupations.order_by("planet__galaxy", "planet__system", "planet__position"):
        if visible_only and not in_bounds(occ.planet, bounds):
            continue
        row = rows.setdefault(occ.owner_id, {"player": occ.owner, "planets": []})
        row["planets"].append({"planet": occ.planet, "points": occ.points, "name": occ.planet_name})
    if not visible_only:
        # enemies without known planets still belong in their table
        enemies = Player.objects.filter(pk__in=enemy_ids - set(rows)).select_related("alliance")
        if query:
            enemies = enemies.filter(name__icontains=query)
        for player in enemies:
            rows[player.pk] = {"player": player, "planets": []}

    grouped = {key: [] for key, _ in GROUPS}
    for row in rows.values():
        player = row["player"]
        status = player.alliance.status_for(own_tag) if player.alliance else ""
        if player.pk in enemy_ids and status != "own":
            status = "enemy"
        row["total"] = sum(p["points"] or 0 for p in row["planets"])
        row["spy"] = None  # last spy report: needs the spy report parser (not there yet)
        grouped.setdefault(status, []).append(row)
    groups = []
    for key, label in GROUPS:
        entries = sorted(grouped.get(key, []), key=lambda r: r["player"].name.lower())
        groups.append({"key": key, "label": label, "rows": entries, "open": key in OPEN_GROUPS or bool(query)})
    return render(
        request,
        "war/player_overview.html",
        {
            "groups": groups,
            "query": query,
            "visible_only": visible_only,
            "has_visibility": bounds is not None,
            "war_settings": WarSettings.load(),
        },
    )


def enemy_list(request):
    """The enemy list: everyone sees it, the war functions right edits it."""
    can_edit = request.user.can_war
    if request.method == "POST":
        if not can_edit:
            messages.error(request, "Keine Berechtigung für Kriegsfunktionen.")
            return redirect("enemy_list")
        name = (request.POST.get("name") or "").strip()
        player = Player.objects.filter(name__iexact=name).first() if name else None
        if player is None:
            messages.error(
                request, f"Spieler „{name}“ ist in iudb nicht bekannt." if name else "Bitte einen Spieler wählen."
            )
        elif EnemyPlayer.objects.filter(player=player).exists():
            messages.info(request, f"{player.name} steht schon auf der Feindesliste.")
        else:
            EnemyPlayer.objects.create(player=player, added_by=request.user)
            AuditEvent.log(request, "war.enemy_added", f"{player.name} als Feind eingetragen")
            messages.success(request, f"{player.name} als Feind eingetragen.")
        return redirect("enemy_list")
    enemies = EnemyPlayer.objects.select_related("player__alliance", "added_by")
    names = (
        list(Player.objects.exclude(enemy_mark__isnull=False).order_by("name").values_list("name", flat=True))
        if can_edit
        else []
    )
    return render(request, "war/enemy_list.html", {"enemies": enemies, "can_edit": can_edit, "player_names": names})


@require_POST
@permission_flag_required("can_war", "Keine Berechtigung für Kriegsfunktionen.")
def enemy_remove(request, pk):
    enemy = get_object_or_404(EnemyPlayer.objects.select_related("player"), pk=pk)
    name = enemy.player.name
    enemy.delete()
    AuditEvent.log(request, "war.enemy_removed", f"{name} von der Feindesliste entfernt")
    messages.success(request, f"{name} von der Feindesliste entfernt.")
    return redirect("enemy_list")


@permission_flag_required("can_war", "Keine Berechtigung für Kriegsfunktionen.")
def war_settings(request):
    """Administration → Krieg."""
    settings_obj = WarSettings.load()
    form = WarSettingsForm(request.POST or None, instance=settings_obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        AuditEvent.log(
            request,
            "war.settings",
            f"Spionage grün bis {settings_obj.spy_green_hours} h, gelb bis {settings_obj.spy_yellow_hours} h",
        )
        messages.success(request, "Kriegseinstellungen gespeichert.")
        return redirect("war_settings")
    return render(request, "war/settings.html", {"form": form})
