"""Tech tree data for the start planner.

The planner's own data (``start_planner.json``) holds the buildings and research of the way to
"Kolonie auf felsigen Planeten" with tuned values. Every other research and building of the tech
tree is added from the database, so any of them can be chosen as a target: costs, research points,
requirements, build time, workers, limit and (as far as the stored effects tell) production and
upkeep. Buildings without known effects count only with their costs.
"""

from __future__ import annotations

import math
import re

from .models import TechItem

RESOURCE_KEYS = {
    "eisen": "eisen",
    "stahl": "stahl",
    "chemie": "chemie",
    "chemische elemente": "chemie",
    "chemische_elemente": "chemie",
    "eis": "eis",
    "wasser": "wasser",
    "energie": "energie",
    "credits": "credits",
    "vv4a": "vv4a",
}
EFFECT_RE = re.compile(
    r"([+−-])\s*([\d.]+(?:,\d+)?)\s+(Eisen|Stahl|Chemie|Eis|Wasser|Energie|Credits|VV4A)\b", re.IGNORECASE
)
CAPACITY_RE = re.compile(r"\+\s*([\d.]+)\s*(?:Einwohnerkapazität|Wohnplätze|bevoelkerungspl)", re.IGNORECASE)
HOURS_RE = re.compile(r"([\d.,]+)\s*Std", re.IGNORECASE)
MINUTES_RE = re.compile(r"([\d.,]+)\s*Min", re.IGNORECASE)
HMS_RE = re.compile(r"^(\d+):(\d{2}):(\d{2})$")


def _number(text: str) -> float:
    text = text.strip()
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", text):
        text = text.replace(".", "")
    return float(text)


def _hours(duration: str) -> float | None:
    """ "8 Std.", "30 Minuten", "1 Std. 30 Min.", "08:00:00" -> hours."""
    duration = (duration or "").strip()
    hms = HMS_RE.match(duration)
    if hms:
        h, m, s = (int(x) for x in hms.groups())
        return h + m / 60 + s / 3600
    hours = HOURS_RE.search(duration)
    minutes = MINUTES_RE.search(duration)
    if not hours and not minutes:
        return None
    return (_number(hours.group(1)) if hours else 0) + (_number(minutes.group(1)) / 60 if minutes else 0)


def _base_ice(value: float) -> float:
    """The game shows ice production "(effektiv)", i.e. times the ice density of the planet of whoever copied the
    page (19,99 at 99,94 %). The planners scale by each planet's own density, so they need the value at 100 %:
    a value a little below a whole number (density 95 % and more) is taken as that number (user, 2027-01-02).
    The built-in data (start_planner.json) already holds the values at 100 %; this is for items added from pages."""
    whole = math.ceil(value)
    return float(whole) if whole and 0.95 <= value / whole <= 1 else value


def _effects(effects: list) -> dict:
    """Production, upkeep, housing and satisfaction from the stored effect lines."""
    prod, cons, cap, sat = {}, {}, 0, 0.0
    for line in effects or []:
        text = str(line)
        capacity = CAPACITY_RE.search(text)
        if capacity:
            cap += int(_number(capacity.group(1)))
            continue
        if "zufriedenheit" in text.lower():
            match = re.search(r"([+−-])\s*(\d+(?:[.,]\d+)?)", text)
            if match:
                value = _number(match.group(2))
                sat += value if match.group(1) == "+" else -value
            continue
        upkeep = text.lower().startswith("betriebskosten") or text.lower().startswith("verbrauch")
        for sign, amount, resource in EFFECT_RE.findall(text):
            key = RESOURCE_KEYS.get(resource.lower())
            if not key:
                continue
            value = _number(amount)
            if key == "eis" and not upkeep and sign not in "−-" and "effektiv" in text.lower():
                value = _base_ice(value)
            if upkeep or sign in "−-":
                cons[key] = cons.get(key, 0) + value
            else:
                prod[key] = prod.get(key, 0) + value
    return {"prod": prod, "cons": cons, "cap": cap, "sat": round(sat, 4)}


TAX_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*%\s*(?:höhere|mehr)\s+Steuereinnahmen"
    r"|\+\s*(\d+(?:[.,]\d+)?)\s*%\s*Steuereinnahmen"
    r"|Steuereinnahmen\D{0,20}?\+\s*(\d+(?:[.,]\d+)?)\s*%"
    r"|steuereinnahmen prozent:\s*(\d+(?:[.,]\d+)?)",  # game data (share link): "steuereinnahmen_prozent"
    re.IGNORECASE,
)


def _tax_bonus(item: TechItem) -> float:
    """Higher tax income in percent from the game text of a building ("75 % höhere Steuereinnahmen")."""
    for text in [*(str(x) for x in item.effects or []), item.description or ""]:
        match = TAX_RE.search(text)
        if match:
            return _number(next(g for g in match.groups() if g))
    return 0.0


def _planner_id(item: TechItem) -> str:
    return item.game_id or item.slug


def extend_planner_data(base: dict) -> dict:
    """``base`` plus every research and building of the tech tree it does not know yet.

    Added research is marked ``extra`` (only researched when a target needs it); added buildings
    keep the ids the game uses, so requirements point at the planner's own entries where they exist.
    """
    known_r = {r["id"] for r in base["R"]} | {r["n"].lower() for r in base["R"]}
    b_names = {n.lower(): b["id"] for b in base["B"] for n in [b["n"], *b.get("aka", [])]}
    known_b = {b["id"] for b in base["B"]} | set(b_names)
    by_name = {r["n"].lower(): r["id"] for r in base["R"]} | b_names
    items = list(
        TechItem.objects.filter(kind__in=[TechItem.Kind.RESEARCH, TechItem.Kind.BUILDING], is_placeholder=False)
        .prefetch_related("costs__resource", "requirements__requires")
        .order_by("name")
    )

    def ref(item: TechItem) -> str:
        return by_name.get(item.name.lower(), _planner_id(item))

    extra_r, extra_b = [], []
    for item in items:
        pid = _planner_id(item)
        costs = {}
        workers = None
        for cost in item.costs.all():
            name = cost.resource.name.lower()
            if name in ("bevölkerung", "bevoelkerung"):
                workers = int(cost.amount)
                continue
            key = RESOURCE_KEYS.get(name) or RESOURCE_KEYS.get(cost.resource.key)
            if key:
                costs[key] = int(cost.amount)
        rr = sorted({ref(r.requires) for r in item.requirements.all() if r.requires.kind == TechItem.Kind.RESEARCH})
        br = sorted({ref(r.requires) for r in item.requirements.all() if r.requires.kind == TechItem.Kind.BUILDING})
        if item.kind == TechItem.Kind.RESEARCH:
            if pid in known_r or item.name.lower() in known_r or not item.fp:
                continue
            extra_r.append(
                {"id": pid, "n": item.name, "fp": int(item.fp), "c": costs, "rr": rr, "br": br, "g": 0, "extra": True}
            )
        else:
            if pid in known_b or item.name.lower() in known_b:
                continue
            attributes = item.attributes or {}
            if attributes.get("levels"):
                continue  # buildings with levels (stores, centres) are not modelled
            hours = _hours(item.duration)
            if hours is None:
                continue
            effects = _effects(item.effects)
            prod, cons = effects["prod"], effects["cons"]
            # a converter turns one resource into another (steel from iron, water from ice)
            conv = bool(prod) and any(k != "energie" for k in cons) and not set(prod) & set(cons)
            workers = workers if workers is not None else int(attributes.get("workers") or 0)
            limit = attributes.get("limit") if attributes.get("limit_scope", "Planet") == "Planet" else None
            entry = {
                "id": pid,
                "n": item.name,
                "c": costs,
                "p": workers,
                "h": round(hours, 4),
                "rr": rr,
                "br": br,
                "max": int(limit) if limit else None,
                "prod": prod,
                "cons": cons,
                "cap": effects["cap"],
                "once": 0,
                "extra": True,
            }
            if effects["sat"]:
                entry["sat"] = effects["sat"]
            tax = _tax_bonus(item)
            if tax:
                entry["tax"] = tax  # higher tax income in percent (flexible goal planner)
            if conv:
                entry["conv"] = True
            extra_b.append(entry)
    return {"R": base["R"] + extra_r, "B": base["B"] + extra_b}


def planner_categories(base: dict) -> dict:
    """Planner id -> tech tree category ("Kategorie"), for narrowing the choice in the flexible goal planner.

    Ids are matched the same way as in :func:`extend_planner_data`: by name for the planner's own entries,
    otherwise by the planner id of the tech item. Entries without a known category are left out.
    """
    by_name = {r["n"].lower(): r["id"] for r in base["R"]}
    by_name |= {n.lower(): b["id"] for b in base["B"] for n in [b["n"], *b.get("aka", [])]}
    result = {}
    items = TechItem.objects.filter(
        kind__in=[TechItem.Kind.RESEARCH, TechItem.Kind.BUILDING], is_placeholder=False
    ).exclude(category="")
    for item in items.only("name", "slug", "game_id", "kind", "category"):
        result.setdefault(by_name.get(item.name.lower(), _planner_id(item)), item.category.strip())
    return result
