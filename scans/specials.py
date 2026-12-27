"""Planet properties ("Besonderheiten") and nebulae: what they do, shown when hovering over them in the scan
list (user, 2026-12-27, values from the game). Names are matched case-insensitively at the start of a property,
so "Natürliche Quelle (15 / h)" gets the text of "Natürliche Quelle"."""

import re
from difflib import SequenceMatcher

SPECIAL_INFO = {
    "Alte Ruinen": "Alte Ruinen sind für das vorgesehene Artefaktsystem von Bedeutung. Vorgesehene Artefaktfundchance: "
    "+10 Prozentpunkte.",
    "Asteroidengürtel": "Maximal 25 Asteroidenminen mit jeweils 160 Eisen pro Stunde als Basiswert. Vorgesehene "
    "Manövrierfähigkeit: −25 %.",
    "Gold": "Maximal 1 Goldmine. Steuerfaktor: +50 %.",
    "Instabiler Kern": "Hinterlegter Forschungsfaktor: −50 %.",
    "Mond": "Ein vorhandener Mond ermöglicht mondbezogene Gebäude, sofern deren Voraussetzungen erfüllt sind.",
    "Natürliche Quelle": "Eine natürliche Quelle stellt Wasser bereit. Sie kann versiegen.",
    "Planetarer Ring": "Hinterlegter Forschungsfaktor: −50 %.",
    "Radioaktiv": "Baukosten: +20 %. Bauzeit: +20 %. Steuereinnahmen: −50 %. Chemiedichte bei Generierung: +30 % bis "
    "+60 %. Bewohnbarkeit bei Generierung: −75 %.",
    "Toxisch": "Baukosten: +20 %. Bauzeit: +20 %. Steuereinnahmen: −50 %. Chemiedichte bei Generierung: +30 % bis "
    "+60 %.",
    "Ureinwohner": "Bei erstmaliger Kolonisation: 200 zusätzliche Einwohner. Wohnraum: 200. Wasserproduktion: 10 bis "
    "40 pro Stunde. Zusätzliche Lagerkapazität: Eis 500, Wasser 500.",
    "Wenig Rohstoffe": "Bei der Planetengenerierung: Eisendichte −30 %, Chemiedichte −30 %, Eisdichte −30 %.",
}

NEBULA_INFO = {
    "Blauer Nebel": "Bewohnbarkeit +100 %, Scannerwarnzeit −75 %, Schilde deaktiviert.",
    "Gelber Nebel": "Radioaktiv, Scannerwarnzeit −50 %, Schilde deaktiviert.",
    "Grüner Nebel": "Eisdichte 0 % bis +50 %, Toxisch, Scannerwarnzeit −50 %, Schilde deaktiviert.",
    "Roter Nebel": "Scannerwarnzeit +100 %, Schilde deaktiviert.",
    "Violetter Nebel": "Eisendichte −90 %, Chemiedichte −90 %, Eisdichte −90 %, Scannerwarnzeit −50 %, Schilde "
    "deaktiviert.",
}

NO_SPECIALS_RE = re.compile(r"keine\s+weiteren\s+besonderen\s+eigenschaften?\.?", re.IGNORECASE)


# properties whose detail in brackets is a quantity worth keeping (user, 2026-12-27)
KEEP_DETAIL = {"Natürliche Quelle", "Ureinwohner"}
# texts of the game page that slipped into the properties
NOT_A_PROPERTY_RE = re.compile(
    r"aktualisieren|keine\s+weiteren|update|spielversion|version|verfügbar|neu\s+laden|bereit\b", re.IGNORECASE
)


def looks_like_property(name: str) -> bool:
    """Unknown names count only if they look like a property: a few words, no sentence or page title
    ("Eine neue Spielversion steht bereit.", "IceUniverse – Update verfügbar" are page texts)."""
    if NOT_A_PROPERTY_RE.search(name) or re.search(r"[.!?–—|]", name):
        return False
    return len(name) <= 30 and len(name.split()) <= 3


def _strip(name: str) -> str:
    return re.sub(r"^[\s*•·-]+", "", name or "").strip()


def known_special(name: str) -> str:
    """The known property a written name stands for, or "": same name in any case, the name followed by more text
    ("Planetarer Ring 3:95:"), a close spelling ("Radioktiv") or the name inside it ("Wasser durch Ureinwohner")."""
    base = _strip(re.sub(r"\s*\(.*\)\s*$", "", name or "")).casefold()
    if not base:
        return ""
    for key in SPECIAL_INFO:
        k = key.casefold()
        if base == k or base.startswith(k + " ") or base.startswith(k + ":"):
            return key
    best, score = "", 0.0
    for key in SPECIAL_INFO:
        ratio = SequenceMatcher(None, base, key.casefold()).ratio()
        if ratio > score:
            best, score = key, ratio
    if score >= 0.85:
        return best
    for key in SPECIAL_INFO:
        if re.search(r"\b" + re.escape(key.casefold()) + r"\b", base):
            return key
    return ""


def clean_special(name: str) -> str:
    """One spelling per property ("*Wenig Rohstoffe", "wenig Rohstoffe" -> "Wenig Rohstoffe"; "Radioktiv" ->
    "Radioaktiv"); unknown names with a capital first letter; "" for texts that are no property."""
    name = _strip(name)
    if not name or NOT_A_PROPERTY_RE.search(name):
        return ""
    known = known_special(name)
    if not known and not any(n.casefold() == name.casefold() for n in NEBULA_INFO) and not looks_like_property(name):
        return ""
    if known and _strip(re.sub(r"\s*\(.*\)\s*$", "", name)).casefold().find(known.casefold()) <= 0:
        # the name itself (maybe misspelt or with trailing text); "Wasser durch Ureinwohner" stays as written
        if not re.search(r"\w\s+" + re.escape(known.casefold()), name.casefold()):
            return known
    return name[:1].upper() + name[1:]


def display_special(part: str) -> str:
    """A stored property as shown: one spelling, the quantity kept for natural sources and natives."""
    name = clean_special(part)
    if not name:
        return ""
    detail = re.search(r"\(([^)]*)\)\s*$", part or "")
    if detail and known_special(part) in KEEP_DETAIL:
        return f"{name} ({detail.group(1)})" if "(" not in name else name
    return name


def special_names(text: str) -> list[str]:
    """The property names in a stored "Besonderheiten" text (one spelling, without details)."""
    names = []
    for part in (text or "").split(","):
        name = clean_special(re.sub(r"\s*\(.*\)\s*$", "", part))
        if name:
            names.append(name)
    return names


def special_info(name: str) -> str:
    """What a property does, or "" if unknown."""
    known = known_special(name)
    if known:
        return SPECIAL_INFO[known]
    base = _strip(name).casefold()
    return next((text for nebula, text in NEBULA_INFO.items() if nebula.casefold() == base), "")


# groups in the property filter (user, 2026-12-27)
NEGATIVE_SPECIALS = {"Instabiler Kern", "Planetarer Ring", "Radioaktiv", "Toxisch", "Wenig Rohstoffe"}
SPECIAL_GROUPS = ("Nebel", "Negative Eigenschaften", "Anderes")


def special_group(name: str) -> str:
    if name in NEBULA_INFO or name.casefold().endswith(" nebel"):
        return "Nebel"
    if name in NEGATIVE_SPECIALS:
        return "Negative Eigenschaften"
    return "Anderes"


def nebula_info(*texts: str) -> tuple[str, str]:
    """The first nebula named in the texts (solar system centre, feature) and what it does."""
    joined = " ".join(t for t in texts if t).casefold()
    for name, text in NEBULA_INFO.items():
        if name.casefold() in joined:
            return name, text
    return "", ""
