from __future__ import annotations

import json
import re

from .models import AuditEvent

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# defaults of a new round (user, 2026-12-27)
DEFAULT_RANKS = [
    {"label": "HP", "text_color": "#ffffff", "bg_color": "#dc2626"},
    {"label": "HC", "text_color": "#ffffff", "bg_color": "#2563eb"},
    {"label": "Pinguin", "text_color": "#ffffff", "bg_color": "#e15205"},
    {"label": "Jedi", "text_color": "#ffffff", "bg_color": "#2563eb"},
]

DEFAULT_PLAYSTYLES = [
    {"label": "Allround-Buddler", "text_color": "#ffffff", "bg_color": "#4b5563"},
    {"label": "Fleeter", "text_color": "#ffffff", "bg_color": "#dc2626"},
    {"label": "Forscher", "text_color": "#ffffff", "bg_color": "#2563eb"},
    {"label": "Händler", "text_color": "#ffffff", "bg_color": "#ca8a04"},
    {"label": "Monarch", "text_color": "#ffffff", "bg_color": "#7c3aed"},
    {"label": "Wandler", "text_color": "#ffffff", "bg_color": "#0d9488"},
    {"label": "Chemie-Buddler", "text_color": "#ffffff", "bg_color": "#16a34a"},
    {"label": "Eisen-Buddler", "text_color": "#ffffff", "bg_color": "#ea580c"},
    {"label": "Eis-Wasser-Buddler", "text_color": "#ffffff", "bg_color": "#0284c7"},
    {"label": "Solo", "text_color": "#000000", "bg_color": "#ffffff"},
    {"label": "Mädchen für alles", "text_color": "#00610b", "bg_color": "#ff00ea"},
]

LEGACY_PLAYSTYLE_LABELS = {
    "buddler": "Allround-Buddler",
    "fleeter": "Fleeter",
    "forscher": "Forscher",
    "haendler": "Händler",
    "monarch": "Monarch",
    "wandler": "Wandler",
    "chemiebuddler": "Chemie-Buddler",
    "eisenbuddler": "Eisen-Buddler",
    "eiswasserbuddler": "Eis-Wasser-Buddler",
}

DEFAULT_GOVERNMENTS = [
    {
        "label": "Demokratie",
        "text_color": "#ffffff",
        "bg_color": "#2563eb",
        "tooltip": (
            "Wissenschaft und technologischer Fortschritt:\n• +15 % Forschungspunkte pro Stunde"
            "\n• -10 % Bauzeit für Forschungsgebäude\n• -15 % Baukosten für Forschungsgebäude"
        ),
    },
    {
        "label": "Diktatur",
        "text_color": "#ffffff",
        "bg_color": "#dc2626",
        "tooltip": (
            "Zentralisierte Wirtschaft und Produktion:\n• +10 % Rohstoffproduktion\n• +5 % Umwandlungsproduktion"
        ),
    },
    {
        "label": "Kommunismus",
        "text_color": "#ffffff",
        "bg_color": "#ea580c",
        "tooltip": "Gemeinschaftliche Organisation des Schiffbaus:\n• -10 % Schiffsbauzeit\n• -5 % Schiffsbaukosten",
    },
    {
        "label": "Monarchie",
        "text_color": "#ffffff",
        "bg_color": "#7c3aed",
        "tooltip": (
            "Handel, Zufriedenheit und Steuereinnahmen:\n• +50 % Handelslagerkapazität"
            "\n• +50 % Wirkung positiver Zufriedenheitsgebäude\n• Kommerztempel: +100 % Steuereinnahmen"
        ),
    },
]


def normalize_hex(value: str, fallback: str) -> str:
    raw = (value or "").strip()
    if not raw:
        return fallback
    if not raw.startswith("#"):
        raw = "#" + raw
    return raw.lower() if HEX_COLOR_RE.match(raw) else fallback


def load_profile_choices() -> dict[str, list[dict]]:
    data = {
        "ranks": [dict(x) for x in DEFAULT_RANKS],
        "playstyles": [dict(x) for x in DEFAULT_PLAYSTYLES],
        "governments": [dict(x) for x in DEFAULT_GOVERNMENTS],
    }
    event = AuditEvent.objects.filter(action="profile.choices_data").order_by("-pk").first()
    if event:
        raw = (event.data or {}).get("payload") or event.message
        try:
            saved = json.loads(raw)
            for key in ("ranks", "playstyles"):
                if isinstance(saved.get(key), list):
                    cleaned = []
                    for item in saved[key]:
                        label = (item.get("label") or "").strip()[:20]
                        if label:
                            cleaned.append(
                                {
                                    "label": label,
                                    "text_color": normalize_hex(item.get("text_color", ""), "#ffffff"),
                                    "bg_color": normalize_hex(item.get("bg_color", ""), "#2563eb"),
                                }
                            )
                    data[key] = cleaned
            if isinstance(saved.get("governments"), list):
                gov_by_name = {g["label"]: g for g in saved["governments"] if g.get("label")}
                for gov in data["governments"]:
                    match = gov_by_name.get(gov["label"])
                    if match:
                        gov["text_color"] = normalize_hex(match.get("text_color", ""), gov["text_color"])
                        gov["bg_color"] = normalize_hex(match.get("bg_color", ""), gov["bg_color"])
        except Exception:
            pass
    return data


def save_profile_choices(request, choices: dict[str, list[dict]]) -> None:
    AuditEvent.log(
        request,
        "profile.choices_data",
        "Auswahlmöglichkeiten für Profile gespeichert",
        data={"payload": json.dumps(choices, ensure_ascii=False)},
    )


def resolve_badge(value: str, items: list[dict], legacy_map: dict[str, str] | None = None) -> dict | None:
    raw = (value or "").strip()
    if not raw:
        return None
    mapped = legacy_map.get(raw.lower(), raw) if legacy_map else raw
    for item in items:
        if item["label"].lower() == mapped.lower():
            return item
    return {"label": mapped, "text_color": "#ffffff", "bg_color": "#4b5563", "tooltip": ""}
