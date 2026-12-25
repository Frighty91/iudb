"""Krieg page: Spielerübersicht (players by diplomacy, war first, then the enemy list; the enemy list as a
dialog), Kriegsstatistiken; Administration → Krieg."""

import re

from django.contrib import messages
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
from .models import EnemyPlayer, War, WarSettings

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
            "enemies": EnemyPlayer.objects.select_related("player__alliance", "added_by"),
            "can_edit": can_edit,
            "player_names": _addable_names() if can_edit else [],
            "open_enemies": request.GET.get("feinde") == "1",
        },
    )


def _addable_names():
    return list(Player.objects.filter(enemy_mark__isnull=True).order_by("name").values_list("name", flat=True))


def _back_to_enemies():
    return redirect(reverse("player_overview") + "?feinde=1")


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


def enemy_list(request):
    """The enemy list lives in a dialog of the player overview; adding needs the war functions right."""
    if request.method != "POST":
        return _back_to_enemies()
    if not request.user.can_war:
        messages.error(request, "Keine Berechtigung für Kriegsfunktionen.")
        return _back_to_enemies()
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
    return _back_to_enemies()


@require_POST
@permission_flag_required("can_war", "Keine Berechtigung für Kriegsfunktionen.")
def enemy_remove(request, pk):
    enemy = get_object_or_404(EnemyPlayer.objects.select_related("player"), pk=pk)
    name = enemy.player.name
    enemy.delete()
    AuditEvent.log(request, "war.enemy_removed", f"{name} von der Feindesliste entfernt")
    messages.success(request, f"{name} von der Feindesliste entfernt.")
    return _back_to_enemies()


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
