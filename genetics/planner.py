"""Point calculation for the genetics planner. Pure functions, no database access."""

from __future__ import annotations

from dataclasses import dataclass, field

from .data import OPTIONS, OPTIONS_BY_KEY, TRAITS, Option


@dataclass
class OptionState:
    option: Option
    selected: bool
    blocked: str = ""  # German reason why it cannot be chosen right now


@dataclass
class Plan:
    levels: dict[str, str]  # trait key -> level key
    selected: set[str]
    available: int
    trait_points: int = 0
    option_points: int = 0
    dropped: list[str] = field(default_factory=list)  # German notes about removed choices
    options: list[OptionState] = field(default_factory=list)

    @property
    def used(self) -> int:
        return self.trait_points + self.option_points

    @property
    def free(self) -> int:
        return self.available - self.used


def _block_reason(option: Option, selected: set[str]) -> str:
    missing = [OPTIONS_BY_KEY[key].name for key in option.requires if key not in selected]
    if missing:
        return "Setzt „" + "“ und „".join(missing) + "“ voraus."
    if option.requires_any and not selected.intersection(option.requires_any):
        names = [OPTIONS_BY_KEY[key].name for key in option.requires_any]
        return "Setzt „" + "“ oder „".join(names) + "“ voraus."
    conflicts = [OPTIONS_BY_KEY[key].name for key in option.excludes if key in selected]
    if conflicts:
        return "Nicht zusammen mit „" + "“ und „".join(conflicts) + "“ wählbar."
    return ""


def evaluate(level_choices: dict[str, str], option_keys, available: int) -> Plan:
    """Validate a selection and sum up the points.

    Unknown keys are ignored. Options whose requirements are missing are dropped (repeatedly,
    so a whole chain goes when its first link goes); of two excluding options the first in
    ``OPTIONS`` order stays.
    """
    levels = {}
    trait_points = 0
    for trait in TRAITS:
        by_key = {level.key: level for level in trait.levels}
        level = by_key.get(level_choices.get(trait.key, ""), by_key[trait.default])
        levels[trait.key] = level.key
        trait_points += level.points

    wanted = {key for key in option_keys if key in OPTIONS_BY_KEY}
    selected: set[str] = set()
    dropped = []
    changed = True
    while changed:
        changed = False
        for option in OPTIONS:
            if option.key in wanted and option.key not in selected and not _block_reason(option, selected):
                selected.add(option.key)
                changed = True
    for option in OPTIONS:
        if option.key in wanted and option.key not in selected:
            dropped.append(f"„{option.name}“ entfernt: {_block_reason(option, selected)}")

    plan = Plan(levels=levels, selected=selected, available=available, trait_points=trait_points, dropped=dropped)
    plan.option_points = sum(OPTIONS_BY_KEY[key].points for key in selected)
    plan.options = [
        OptionState(option, option.key in selected, "" if option.key in selected else _block_reason(option, selected))
        for option in OPTIONS
    ]
    return plan


def research_points(effects_by_game_id: dict[str, list[str]], sources: dict[str, tuple[str, int]]) -> int:
    """Genetics points from owned research: the effect "genetikpunkte: N", else the known default."""
    total = 0
    for game_id, effects in effects_by_game_id.items():
        points = None
        for effect in effects:
            name, _, value = str(effect).partition(":")
            value = value.strip().lstrip("+")
            if name.strip().lower() == "genetikpunkte" and value.isdigit():
                points = int(value)
        if points is None and game_id in sources:
            points = sources[game_id][1]
        total += points or 0
    return total
