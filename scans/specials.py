"""Planet properties ("Besonderheiten") and nebulae: what they do, shown when hovering over them in the scan
list (user, 2026-12-27, values from the game). Names are matched case-insensitively at the start of a property,
so "Natürliche Quelle (15 / h)" gets the text of "Natürliche Quelle"."""

import re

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


def clean_special(name: str) -> str:
    """One spelling per property: without a leading "*" and spaces, known names as in SPECIAL_INFO, others with a
    capital first letter ("*Wenig Rohstoffe", "wenig Rohstoffe" -> "Wenig Rohstoffe")."""
    name = re.sub(r"^[\s*•·-]+", "", name or "").strip()
    folded = name.casefold()
    for key in SPECIAL_INFO:
        if folded == key.casefold():
            return key
    return name[:1].upper() + name[1:]


def special_names(text: str) -> list[str]:
    """The property names in a stored "Besonderheiten" text, without details in brackets."""
    names = []
    for part in (text or "").split(","):
        name = clean_special(re.sub(r"\s*\(.*\)\s*$", "", part))
        if name and not NO_SPECIALS_RE.search(name):
            names.append(name)
    return names


def special_info(name: str) -> str:
    """What a property does, or "" if unknown."""
    folded = clean_special(name).casefold()
    for key, text in SPECIAL_INFO.items():
        if folded.startswith(key.casefold()):
            return text
    return ""


def nebula_info(*texts: str) -> tuple[str, str]:
    """The first nebula named in the texts (solar system centre, feature) and what it does."""
    joined = " ".join(t for t in texts if t).casefold()
    for name, text in NEBULA_INFO.items():
        if name.casefold() in joined:
            return name, text
    return "", ""
