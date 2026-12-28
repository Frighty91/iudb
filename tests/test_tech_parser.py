from ingest.parsers.base import detect
from ingest.parsers.building_info import BuildingInfoParser
from ingest.parsers.research_info import ResearchInfoParser
from ingest.parsers.tech_common import parse_cost_line
from tests.helpers import fixture_text
from tests.tech_texts import building_text


def test_research_dialog_real_sample():
    result = ResearchInfoParser().parse(fixture_text("research_dialog_2026-12-09.txt"))
    assert len(result.records) == 1
    data = result.records[0].data
    assert data["kind"] == "research"
    assert data["name"] == "Wo finde ich die besten Pornoseiten?"
    assert data["category"] == "Unifragen"
    assert data["attributes"]["evo"] == 1
    assert data["attributes"]["first_researched"] == "Cryon, 28.11.2026 14:23"
    assert data["fp"] == 9600
    assert data["costs"] == {}
    assert data["description"] == ""  # „Beschreibung folgt.“
    assert data["requires"] == [
        {"name": "Was mache ich heute Abend?", "level": None, "kind": "research"},
        {"name": "Internet", "level": None, "kind": "research"},
        {"name": "universitaet", "level": None, "kind": "building"},
    ]
    assert data["enables"] == [
        {"name": "exterrestrisches Siedeln", "level": None, "kind": "research"},
        {"name": "semiintelligente KI Technik", "level": None, "kind": "research"},
    ]
    assert data["effects"] == ["bevoelkerungswachstum prozent: -5"]


def test_building_section_real_sample():
    result = BuildingInfoParser().parse(fixture_text("building_section_2026-12-09.txt"))
    assert len(result.records) == 1
    record = result.records[0]
    data = record.data
    assert data["kind"] == "building"
    assert data["name"] == "Stahlbunker"
    assert data["costs"] == {"Eisen": 2000, "Stahl": 600}
    assert data["duration"] == "3 Std."
    assert data["requires"] == [{"name": "Bunkerbau", "level": None, "kind": "research"}]
    assert data["effects"] == ["+1.000 stahlbunkerkapazitaet"]
    attrs = data["attributes"]
    assert attrs["max_level"] == 6
    assert attrs["points"] == 38
    assert attrs["workers"] == 0
    assert len(attrs["levels"]) == 6
    assert attrs["levels"][5] == {"Stufe": 6, "Eisen": 64000, "Stahl": 19200, "Stahlschutz": 6000}
    assert data["description"].startswith("Stahl ist das Rückgrat")
    assert record.warnings == []


def test_several_buildings_in_one_paste_collapsed_ones_skipped():
    text = "\n".join(
        [
            "Gebäude",
            building_text("Kleine Eisenmine", "Eisen: 100 · Stahl: 50"),
            "Zelt",
            "👁 Einblenden",
            building_text("Universität", "Eisen: 5.000 · Stahl: 2.000", buildings=("Kontrollzentrum",)),
        ]
    )
    records = BuildingInfoParser().parse(text).records
    assert [r.data["name"] for r in records] == ["Kleine Eisenmine", "Universität"]
    assert records[1].data["requires"] == [{"name": "Kontrollzentrum", "level": None, "kind": "building"}]


def test_cost_line_variants():
    assert parse_cost_line("Eisen: 2.000Stahl: 600") == {"Eisen": 2000, "Stahl": 600}
    assert parse_cost_line("Eisen: 45.000 · Stahl: 22.500 · Credits: 7.500") == {
        "Eisen": 45000,
        "Stahl": 22500,
        "Credits": 7500,
    }


def test_detection_real_samples():
    assert detect(fixture_text("research_dialog_2026-12-09.txt")).key == "research_info"
    assert detect(fixture_text("building_section_2026-12-09.txt")).key == "building_info"
    assert detect(fixture_text("geo_report_2026-12-09.txt")).key == "geo_report"


def _level_building(level: str, costs: str) -> str:
    """A building with levels as in the buildings list of 2026-12-26 (level line on one line)."""
    return "\n".join(
        [
            "Gebäude",
            "Kolonisationszentrum",
            "👁 Ausblenden",
            f"Stufe: {level} · Nächste: {int(level.split('/')[0]) + 1} · Planetenkapazität: 2 / 2",
            "⏱ 18 Std.",
            "👥 200",
            "Produktion",
            "+1 kolonien",
            "Kosten",
            costs,
        ]
    )


def test_building_with_levels_keeps_only_level_one_costs():
    # level 0: "Kosten" are the costs of level 1
    first = BuildingInfoParser().parse(_level_building("0 / 8", "Eisen: 50.000Stahl: 25.000Credits: 1.000"))
    data = first.records[0].data
    assert data["costs"] == {"Eisen": 50000, "Stahl": 25000, "Credits": 1000}
    assert data["attributes"]["max_level"] == 8
    # level 1 built: "Kosten" are those of level 2 and must not become the building's costs
    built = BuildingInfoParser().parse(_level_building("1 / 8", "Eisen: 50.000VV4A: 15.000Credits: 20.000"))
    data = built.records[0].data
    assert data["costs"] == {}
    assert data["attributes"]["max_level"] == 8
    assert data["attributes"]["owned_count"] == 1
    # they are kept as the costs of level 2 (level choice in the tech tree)
    assert data["level_costs"]["2"]["costs"] == {"Eisen": 50000, "VV4A": 15000, "Credits": 20000}
    assert first.records[0].data["level_costs"]["1"]["costs"]["Eisen"] == 50000


def test_building_level_from_next_real_sample():
    # the game showed "Stufe: 0 / 8 · Nächste: 2" while level 1 was being built (2026-12-28): the costs are those
    # of level 2, not the base costs
    records = BuildingInfoParser().parse(fixture_text("buildings_next_level_2026-12-28.txt")).records
    by_name = {r.data["name"]: r.data for r in records}
    kz = by_name["Kolonisationszentrum"]
    assert kz["costs"] == {}
    assert list(kz["level_costs"]) == ["2"]
    assert kz["level_costs"]["2"]["costs"]["VV4A"] == 15000
    assert kz["level_costs"]["2"]["duration"] == "18 Std."
    store = by_name["Chemielager"]
    assert store["costs"] == {} and list(store["level_costs"]) == ["4"]
