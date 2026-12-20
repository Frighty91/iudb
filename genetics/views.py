from django.db.models import Q
from django.shortcuts import render

from techtree.models import OwnedTech, TechItem, make_slug

from .data import GROUPS, POINT_SOURCES, TRAITS
from .planner import evaluate, research_points

MAX_POINTS = 999


def _owned_sources(user):
    """Owned research that grants genetics points, keyed by game id (matched by game id or slug)."""
    slugs = {make_slug(name): game_id for game_id, (name, _) in POINT_SOURCES.items()}
    owned = (
        OwnedTech.objects.filter(user=user, item__kind=TechItem.Kind.RESEARCH)
        .filter(Q(item__game_id__in=list(POINT_SOURCES)) | Q(item__slug__in=list(slugs)))
        .select_related("item")
    )
    found = {}
    for mark in owned:
        game_id = mark.item.game_id if mark.item.game_id in POINT_SOURCES else slugs.get(mark.item.slug)
        if game_id:
            found[game_id] = mark.item
    return found


def _manual_points(raw: str) -> int | None:
    raw = (raw or "").strip()
    return min(int(raw), MAX_POINTS) if raw.isdigit() else None


def planner(request):
    owned = _owned_sources(request.user)
    from_research = research_points({gid: item.effects or [] for gid, item in owned.items()}, POINT_SOURCES)
    manual = _manual_points(request.GET.get("punkte"))
    plan = evaluate(
        {trait.key: request.GET.get(trait.key, "") for trait in TRAITS},
        request.GET.getlist("o"),
        manual if manual is not None else from_research,
    )
    sources = [
        {"name": name, "points": points, "item": owned.get(game_id)}
        for game_id, (name, points) in POINT_SOURCES.items()
    ]
    groups = [(group, [state for state in plan.options if state.option.group == group]) for group in GROUPS]
    context = {
        "plan": plan,
        "traits": [(trait, plan.levels[trait.key]) for trait in TRAITS],
        "groups": groups,
        "sources": sources,
        "from_research": from_research,
        "manual": manual,
    }
    template = "genetics/_planner.html" if request.headers.get("HX-Request") else "genetics/planner.html"
    return render(request, template, context)
