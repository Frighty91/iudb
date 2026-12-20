"""Genetics options of the game ("Staatsform & Genetik").

Source: the community tool "Icewars Genetik Planner" V0.22 by Michael Wallner (``genetik.xml``),
from the predecessor game IceWars. IceUniverse uses the same system (same research rewards, same
option names such as "Schifflebauen"), but point values changed between rounds: a screenshot of a
later IceWars round shows e.g. "Bau auf Bau" -10 % for 5 points instead of 10. Check the values
against the game and correct them here; nothing is stored in the database.

Fixes against the original file: duplicate keys (``LVI_LO`` twice, ``MWM`` twice) renamed, the
second "+20 %" of "Wissen ist Nacht" read as -20 %, the shield levels completed with the recharge
bonus shown in the tool, and the cumulative ship queue hours of the tool added to the descriptions.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Level:
    key: str  # used in the URL, e.g. "p10" for +10 %, "m20" for -20 %
    label: str
    points: int  # > 0 costs points, < 0 gives points back


@dataclass(frozen=True)
class Trait:
    """Changeable trait: exactly one level is active, the neutral level costs nothing."""

    key: str
    name: str
    description: str
    levels: tuple[Level, ...]
    default: str = "0"


@dataclass(frozen=True)
class Option:
    """Permanent trait, bought once."""

    key: str
    name: str
    points: int
    description: str
    group: str
    requires: tuple[str, ...] = ()  # all of these
    requires_any: tuple[str, ...] = ()  # at least one of these
    excludes: tuple[str, ...] = ()
    uncertain: str = ""  # note shown when the source is unclear


# Research that grants genetics points: game id -> points (fallback if the effects are missing).
POINT_SOURCES = {
    "human_gnome_projekt": ("Human Gnome Projekt", 5),
    "genetik": ("Genetik", 10),
    "genetik_v2": ("Genetik V2", 10),
}


def _levels(*pairs) -> tuple[Level, ...]:
    return tuple(Level(key, label, points) for key, label, points in pairs)


TRAITS: tuple[Trait, ...] = (
    Trait(
        "MB",
        "Meister des Buddelns",
        "Fördermenge von Eisen, chemischen Elementen und Eis – zum Guten wie zum Schlechten.",
        _levels(("m20", "−20 %", -3), ("m10", "−10 %", -1), ("0", "±0 %", 0), ("p10", "+10 %", 3), ("p20", "+20 %", 6)),
    ),
    Trait(
        "MU",
        "Meister der Umwandlung",
        "Umwandlungseffektivität für Stahl, VV4A und Wasser.",
        _levels(
            ("m10", "−10 %", -3),
            ("m5", "−5 %", -1),
            ("0", "±0 %", 0),
            ("p5", "+5 %", 3),
            ("p10", "+10 %", 6),
            ("p15", "+15 %", 9),
        ),
    ),
    Trait(
        "BB",
        "Bau auf Bau auf Bau auf Bau auf",
        "Bauzeit der Gebäude.",
        _levels(("p10", "+10 %", -2), ("p5", "+5 %", -1), ("0", "±0 %", 0), ("m5", "−5 %", 5), ("m10", "−10 %", 10)),
    ),
    Trait(
        "IB",
        "Ich steh auf billig",
        "Baukosten der Gebäude. Wer goldene Wasserhähne will, zahlt drauf.",
        _levels(
            ("p25", "+25 %", -4),
            ("p10", "+10 %", -2),
            ("0", "±0 %", 0),
            ("m10", "−10 %", 4),
            ("m20", "−20 %", 8),
            ("m30", "−30 %", 12),
            ("m40", "−40 %", 16),
            ("m50", "−50 %", 20),
        ),
    ),
    Trait(
        "ISS",
        "Ich bau gerne Schiffe",
        "Bauzeit der Schiffe.",
        _levels(
            ("p20", "+20 %", -3),
            ("p10", "+10 %", -1),
            ("0", "±0 %", 0),
            ("m5", "−5 %", 2),
            ("m10", "−10 %", 5),
            ("m20", "−20 %", 9),
            ("m35", "−35 %", 11),
        ),
    ),
    Trait(
        "IBS",
        "Jetzt neu, Jetzt BILLIG, Schiffe!!",
        "Baukosten der Schiffe.",
        _levels(
            ("p20", "+20 %", -3),
            ("p10", "+10 %", -1),
            ("0", "±0 %", 0),
            ("m10", "−10 %", 3),
            ("m20", "−20 %", 6),
            ("m30", "−30 %", 9),
        ),
    ),
    Trait(
        "WIS",
        "Wissen ist Nacht",
        "Forschungspunkte.",
        _levels(
            ("m20", "−20 %", -4),
            ("m10", "−10 %", -2),
            ("0", "±0 %", 0),
            ("p5", "+5 %", 5),
            ("p10", "+10 %", 8),
            ("p20", "+20 %", 12),
        ),
    ),
    Trait(
        "RAN",
        "Research the Apokalypse NOW",
        "Zusätzliche Plätze in der Forschungsschleife.",
        _levels(("0", "+0 Plätze", 0), ("p1", "+1 Platz", 3)),
    ),
    Trait(
        "SP",
        "Schildpfuscherei",
        "Schildstärke (SSt) und Aufladegeschwindigkeit (SLg) aller planetaren Schilde.",
        _levels(
            ("0", "±0 %", 0),
            ("p1", "+25 % SSt, +10 % SLg", 2),
            ("p2", "+50 % SSt, +20 % SLg", 4),
            ("p3", "+75 % SSt, +30 % SLg", 6),
            ("p4", "+100 % SSt, +40 % SLg", 8),
            ("p5", "+125 % SSt, +50 % SLg", 10),
        ),
    ),
)

BUILD = "Bauen und Bauschleife"
IKEA = "Baufreiminuten (Ikea)"
SHIPS = "Schiffe und Werften"
COLONY = "Planeten und Kolonisation"
DEFENSE = "Verteidigung und Schilde"
OTHER = "Sonstiges"
GROUPS = (BUILD, IKEA, SHIPS, COLONY, DEFENSE, OTHER)

_BAUGRUPPE = "Baufreiminuten werden auch für {} nutzbar. Setzt den Lehrling von Ikea voraus."

OPTIONS: tuple[Option, ...] = (
    # building and build queue
    Option(
        "MDP",
        "Meister der Peitschen",
        4,
        "Die Nachteile der Bauschleife fallen weg: keine Zeit- und Ressourcenaufschläge mehr.",
        BUILD,
    ),
    Option("IWMZ_0", "Ich will mehr Zeit", 5, "Gebäudebauschleife +1 (überall ein Gebäude mehr).", BUILD),
    Option("IWMZ_1", "Ich will noch mehr Zeit", 6, "Gebäudebauschleife +1 (insgesamt +2).", BUILD, ("IWMZ_0",)),
    Option("IWMZ_2", "Und noch viel mehr Zeit", 7, "Gebäudebauschleife +1 (insgesamt +3).", BUILD, ("IWMZ_1",)),
    Option(
        "ISG",
        "Ich will Spaß und geb Gas",
        8,
        "Von jedem Zufriedenheitsgebäude 5 zusätzlich baubar (+5 Parks, +5 Tavernen, +5 Waffelstände …).",
        BUILD,
    ),
    Option(
        "SON",
        "Sonnenschein, ohh du mein Sonnenschein",
        2,
        "Baulimit der orbitalen Solarkraftwerke +5, also 10 pro Planet.",
        BUILD,
    ),
    # build-free minutes
    Option(
        "LVI",
        "Lehrling von Ikea",
        5,
        "100 % der Zeit, in der auf einem Planeten nichts gebaut wird, werden zu Baufreiminuten – "
        "nutzbar nur für Förderungsanlagen. Planetengebunden.",
        IKEA,
        excludes=("MDI",),
    ),
    Option(
        "MDI",
        "Meister von Ikea",
        9,
        "80 % der Zeit ohne Bau werden zu Baufreiminuten, nutzbar für jedes Gebäude. Planetengebunden.",
        IKEA,
        excludes=("LVI",),
    ),
    Option("LVI_ST", "Baugruppe Stroand", 3, _BAUGRUPPE.format("Freizeitgebäude"), IKEA, ("LVI",)),
    Option("LVI_LO", "Baugruppe Loook", 4, _BAUGRUPPE.format("Wirtschaftsgebäude"), IKEA, ("LVI",)),
    Option("LVI_RE", "Baugruppe Resorasch", 5, _BAUGRUPPE.format("Forschungsgebäude"), IKEA, ("LVI",)),
    Option("LVI_GU", "Baugruppe Guck", 3, _BAUGRUPPE.format("Beobachtungsgebäude"), IKEA, ("LVI",)),
    Option("LVI_LA", "Baugruppe Loager", 4, _BAUGRUPPE.format("Lager und Bunker"), IKEA, ("LVI",)),
    Option(
        "LVI_BE",
        "Baugruppe Bedfor",
        3,
        _BAUGRUPPE.format("Bevölkerungsgebäude"),
        IKEA,
        ("LVI",),
        uncertain="Gebäudegruppe vermutet; die Vorlage nennt hier irrtümlich „Lager und Bunker“.",
    ),
    Option(
        "LVI_SK",
        "Baugruppe Skon",
        4,
        _BAUGRUPPE.format("Raumfahrtgebäude"),
        IKEA,
        ("LVI",),
        uncertain="Gebäudegruppe vermutet; die Vorlage nennt hier irrtümlich „Lager und Bunker“.",
    ),
    Option("LVI_BU", "Baugruppe Bumms", 5, _BAUGRUPPE.format("Verteidigungsgebäude"), IKEA, ("LVI",)),
    Option(
        "LVI_MA",
        "Einführung von Montageanleitungen",
        2,
        "Das Abflachen der Umwandlung zu Baufreiminuten setzt 48 h später ein, erst nach 5 Tagen. "
        "Achtung: Beim Aktivieren verfallen alle bis dahin angesammelten Baufreiminuten.",
        IKEA,
        requires_any=("LVI", "MDI"),
    ),
    Option("MVI_CC", "IKEA Club Card", 1, "Umwandlung zu Baufreiminuten +5 % (auf 85 %).", IKEA, ("MDI",)),
    Option("MVI_MC", "IKEA Master Club Card", 1, "Umwandlung zu Baufreiminuten +5 % (auf 90 %).", IKEA, ("MVI_CC",)),
    Option("MVI_PC", "IKEA Platin Club Card", 2, "Umwandlung zu Baufreiminuten +10 % (auf 100 %).", IKEA, ("MVI_MC",)),
    # ships and shipyards
    Option(
        "SCHB",
        "Schifflebauen",
        1,
        "Der kleine orbitale Werftkomplex (+1 mittlere und +5 kleine orbitale Werften) wird auf jedem Planeten baubar.",
        SHIPS,
    ),
    Option("SNG_1", "Schifflebauen The Next Gen", 4, "Schiffbauschleife +2 h (insgesamt +2 h).", SHIPS),
    Option("SNG_2", "Schifflebauen V2", 3, "Schiffbauschleife +3 h (insgesamt +5 h).", SHIPS, ("SNG_1",)),
    Option("SNG_3", "Schifflebauen (mist mir …)", 2, "Schiffbauschleife +4 h (insgesamt +9 h).", SHIPS, ("SNG_2",)),
    Option("SNG_4", "Schifflebauen V43", 3, "Schiffbauschleife +4 h (insgesamt +13 h).", SHIPS, ("SNG_3",)),
    Option("SNG_5", "Schifflebauen V44", 2, "Schiffbauschleife +5 h (insgesamt +18 h).", SHIPS, ("SNG_4",)),
    Option("SNG_6", "Schifflebauen V45", 1, "Schiffbauschleife +6 h (insgesamt +24 h).", SHIPS, ("SNG_5",)),
    Option("SQD", "Schifflebauen Quick and Dirty", 4, "Malus der Schiffbauschleife −75 %.", SHIPS),
    Option(
        "MWK",
        "Meister der kleinen Werften",
        5,
        "Auf jedem Planeten je 10 kleine Werften orbital und planetar zusätzlich.",
        SHIPS,
    ),
    Option(
        "MWM",
        "Meister der mittleren Werften",
        5,
        "10 mittlere Werften zusätzlich, je 5 im Orbit und am Planeten.",
        SHIPS,
    ),
    Option("MWG", "Meister der großen Werften", 5, "Pro Planet eine DN-Werft und eine große Werft mehr.", SHIPS),
    # planets
    Option(
        "MDB",
        "Meister der Bunker",
        2,
        "Einmalig Bunker auf dem Heimatplaneten für 20.000 Eisen, 15.000 Stahl, 7.500 VV4A, "
        "20.000 chem. Elemente, 10.000 Eis, 10.000 Wasser und 25.000 Energie.",
        COLONY,
    ),
    Option(
        "IWH",
        "Ich will es hübsch",
        2,
        "Lebensbedingungen des Heimatplaneten einmalig +50 % (mehr Bevölkerungswachstum, "
        "stärkere Zufriedenheitsgebäude).",
        COLONY,
    ),
    Option(
        "MDN",
        "Meister der Neugier",
        3,
        "Unzerstörbarer Galaxiescanner auf dem Heimatplaneten: +2 Galaxien und +60 Sonnensysteme in der eigenen "
        "Galaxie Sichtweite.",
        COLONY,
    ),
    Option("DJA", "Dont jump around und ich bin platt", 2, "Besiedeln von Planeten mit 0 bis 5 G Gravitation.", COLONY),
    Option("IBP", "Ich bin Platt V2.0", 2, "Besiedeln von Planeten bis 12 G Gravitation.", COLONY, ("DJA",)),
    Option(
        "ART",
        "Artefakte sind mein Leben",
        3,
        "Artefaktsammelbasencenter 95 % billiger und eine Stufe mehr.",
        COLONY,
    ),
    # defense and shields
    Option(
        "EINM",
        "Der Einmauerer",
        5,
        "Verteidigungsanlagen +50 % Panzerung, nach einem Kampf werden 0–50 % wieder aufgebaut. "
        "Bunker und Lager kosten die Hälfte und sind doppelt so schnell gebaut.",
        DEFENSE,
    ),
    Option("HS", "HardSchilds", 3, "Planetare Schilde (z. B. planetares Alpha-Schild) wirken auch in Nebeln.", DEFENSE),
    Option(
        "SS",
        "SchildeSchildeSchilde",
        4,
        "Jede neu errichtete Basis bekommt ein Schild; die Stärke hängt vom Basistyp ab.",
        DEFENSE,
    ),
    # other
    Option(
        "ANX",
        "Änderfix",
        2,
        "Genetik lässt sich schon nach 24 Stunden statt nach 7 Tagen wieder ändern.",
        OTHER,
    ),
)

TRAITS_BY_KEY = {trait.key: trait for trait in TRAITS}
OPTIONS_BY_KEY = {option.key: option for option in OPTIONS}
