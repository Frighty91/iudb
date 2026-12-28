import pytest
from django.urls import reverse

from ingest.services import submit
from techtree.graph import buildable_ids, plan_for
from techtree.models import OwnedTech, Requirement, TechItem
from tests.helpers import fixture_text
from tests.tech_texts import building_text, research_text

pytestmark = pytest.mark.django_db

PORNO = "Wo finde ich die besten Pornoseiten?"
ABEND = "Was mache ich heute Abend?"


@pytest.fixture
def tree(member):
    submit(research_text("Computertechnik", "1.000"), member)
    submit(building_text("Universität", "Eisen: 5.000 · Stahl: 2.000", research=("Computertechnik",)), member)
    submit(research_text("Internet", "5.000", research=("Computertechnik",), buildings=("universitaet",)), member)
    submit(research_text(ABEND, "480", research=("Internet",)), member)
    submit(fixture_text("research_dialog_2026-12-09.txt"), member)


def test_items_and_requirements_created(tree):
    porno = TechItem.objects.get(name=PORNO)
    assert not porno.is_placeholder
    assert porno.fp == 9600
    assert porno.category == "Unifragen"
    assert set(porno.requirements.values_list("requires__name", flat=True)) == {ABEND, "Internet", "Universität"}
    siedeln = TechItem.objects.get(name="exterrestrisches Siedeln")
    assert siedeln.is_placeholder
    assert siedeln.requirements.filter(requires=porno).exists()


def test_internal_building_name_maps_to_display_name(member):
    submit(research_text("Internet", "5.000", buildings=("universitaet",)), member)
    uni = TechItem.objects.get(slug="universitaet")
    assert uni.is_placeholder and uni.kind == "building" and uni.name == "universitaet"
    submit(building_text("Universität", "Eisen: 5.000 · Stahl: 2.000"), member)
    uni.refresh_from_db()
    assert not uni.is_placeholder
    assert uni.name == "Universität"
    assert uni.attributes["points"] == 50


def test_real_building_sample(member):
    submit(fixture_text("building_section_2026-12-09.txt"), member)
    bunker = TechItem.objects.get(name="Stahlbunker")
    assert bunker.kind == "building"
    assert {c.resource.key: c.amount for c in bunker.costs.all()} == {"eisen": 2000, "stahl": 600}
    assert bunker.attributes["max_level"] == 6
    assert TechItem.objects.get(name="Bunkerbau").is_placeholder


def test_planner_order_and_sums(tree):
    plan = plan_for(TechItem.objects.get(name=PORNO), owned_ids=set())
    names = [s.name for s in plan.steps]
    assert names.index("Computertechnik") < names.index("Universität") < names.index("Internet")
    assert names.index("Internet") < names.index(ABEND) < names.index(PORNO)
    assert names[-1] == PORNO
    assert plan.total_fp == 1000 + 5000 + 480 + 9600
    assert plan.totals == {"Eisen": 5000, "Stahl": 2000}
    assert not plan.cycle


def test_planner_skips_owned(tree, member):
    for name in ("Universität", "Computertechnik", "Internet"):
        OwnedTech.objects.create(user=member, item=TechItem.objects.get(name=name))
    owned = set(OwnedTech.objects.filter(user=member).values_list("item_id", flat=True))
    plan = plan_for(TechItem.objects.get(name=PORNO), owned)
    assert [s.name for s in plan.steps] == [ABEND, PORNO]


def test_planner_duration(member_client, member, tree):
    from datetime import timedelta

    from django.utils import timezone

    from economy.models import PlanetStatus
    from ingest.models import Paste

    porno = TechItem.objects.get(name=PORNO)
    url = reverse("planner")
    response = member_client.get(url, {"ziel": porno.slug})
    assert response.context["duration"] is None and "Trag deine Forschungspunkte" in response.content.decode()
    # rate from the planet sidebar: global per player, so the newest snapshot counts (no sum)
    now = timezone.now()
    for position, rate, age in ((1, 700.0, 2), (2, 802.0, 1)):
        PlanetStatus.objects.create(
            user=member,
            galaxy=3,
            system=42,
            position=position,
            fp_per_hour=rate,
            seen_at=now - timedelta(hours=age),
            is_latest=True,
            paste=Paste.objects.create(raw_text=f"status {position}", submitted_by=member),
        )
    response = member_client.get(url, {"ziel": porno.slug})
    assert response.context["rate"] == 802.0
    assert response.context["duration"]["hours"] == 16080 / 802
    assert "20 Std." in response.content.decode()
    # a rate typed in the form wins, German decimal comma
    response = member_client.get(url, {"ziel": porno.slug, "fph": "1.608,0"})
    assert response.context["duration"]["hours"] == 10
    assert "10 Std." in response.content.decode()


def test_hours_text():
    from core.templatetags.iudb import hours_text

    assert hours_text(0.75) == "45 Min."
    assert hours_text(5 + 1 / 3) == "5 Std. 20 Min."
    assert hours_text(24) == "1 Tag"
    assert hours_text(76) == "3 Tage 4 Std."


def test_repasting_changed_page_records_revision(tree, member):
    changed = fixture_text("research_dialog_2026-12-09.txt").replace("9.600", "10.000")
    result = submit(changed, member)
    assert result.paste.result[0]["status"] == "updated"
    porno = TechItem.objects.get(name=PORNO)
    assert porno.fp == 10000
    assert porno.revisions.first().changes["fp"] == {"vorher": 9600, "nachher": 10000}


def test_tech_changes_page(member_client, member, tree):
    url = reverse("tech_changes")
    body = member_client.get(url).content.decode()
    assert "Noch keine Änderungen" in body  # the tree fixture only created items
    assert member_client.get(url, {"neu": "1"}).context["groups"]
    changed = fixture_text("research_dialog_2026-12-09.txt").replace("9.600", "10.000")
    paste = submit(changed, member).paste
    response = member_client.get(url)
    groups = response.context["groups"]
    assert len(groups) == 1 and groups[0]["paste"] == paste
    item, lines = groups[0]["changed"][0]
    assert item.name == PORNO and "FP: 9.600 → 10.000" in lines
    assert "FP: 9.600 → 10.000" in response.content.decode()


def test_describe_changes():
    from techtree.views import describe_changes

    lines = describe_changes(
        {
            "costs": {"vorher": {"Eisen": 100, "Stahl": 50}, "nachher": {"Eisen": 120, "Stahl": 50, "Chemie": 5}},
            "requires": {"vorher": ["A", "B"], "nachher": ["B", "C"]},
            "attr_workers": {"vorher": None, "nachher": 10},
        }
    )
    assert lines == [
        "Kosten Chemie: – → 5",
        "Kosten Eisen: 100 → 120",
        "Voraussetzungen neu: C",
        "Voraussetzungen entfallen: A",
        "workers: – → 10",
    ]


def test_enables_edge_replaced_when_page_repasted(tree, member):
    porno = TechItem.objects.get(name=PORNO)
    assert Requirement.objects.filter(origin=porno, requires=porno).count() == 2
    text = fixture_text("research_dialog_2026-12-09.txt").replace(
        "forschungen: exterrestrisches Siedeln, semiintelligente KI Technik", "forschungen: exterrestrisches Siedeln"
    )
    submit(text, member)
    assert Requirement.objects.filter(origin=porno, requires=porno).count() == 1


def test_views(member_client, tree):
    porno = TechItem.objects.get(name=PORNO)
    bunker_text = fixture_text("building_section_2026-12-09.txt")
    member_client.post(reverse("paste_new"), {"text": bunker_text})
    bunker = TechItem.objects.get(name="Stahlbunker")
    assert member_client.get(reverse("tech_list")).status_code == 200
    assert member_client.get(reverse("tech_detail", args=[porno.slug])).status_code == 200
    detail = member_client.get(reverse("tech_detail", args=[bunker.slug])).content.decode()
    assert "Ausbaustufen" in detail and "64.000" in detail
    assert member_client.get(reverse("tech_graph")).status_code == 200
    data = member_client.get(reverse("tech_graph_json"), {"focus": porno.slug}).json()
    assert {n["label"] for n in data["nodes"]} >= {PORNO, "Internet", "Universität", "Computertechnik"}
    response = member_client.get(reverse("planner"), {"ziel": porno.slug})
    assert "16.080" in response.content.decode()  # FP-Summe
    toggle = member_client.post(reverse("tech_toggle_owned", args=[porno.slug]))
    assert toggle.status_code == 200
    assert OwnedTech.objects.filter(item=porno).exists()


def test_list_groups_and_owned_marks(member_client, member, tree):
    porno = TechItem.objects.get(name=PORNO)
    OwnedTech.objects.create(user=member, item=porno)

    response = member_client.get(reverse("tech_list"))
    groups = response.context["groups"]
    assert [g["kind"] for g in groups] == sorted((g["kind"] for g in groups), key=TechItem.Kind.values.index)
    assert sum(g["owned"] for g in groups) == 1
    assert response.context["owned_count"] == 1

    owned_only = member_client.get(reverse("tech_list"), {"status": "vorhanden"}).context["groups"]
    assert [i.name for g in owned_only for c in g["categories"] for i in c["items"]] == [PORNO]
    missing = member_client.get(reverse("tech_list"), {"status": "fehlt"}).context["groups"]
    assert PORNO not in {i.name for g in missing for c in g["categories"] for i in c["items"]}

    data = member_client.get(reverse("tech_graph_json"), {"focus": porno.slug}).json()
    owned_labels = {n["label"] for n in data["nodes"] if n["owned"]}
    assert owned_labels == {PORNO}


def test_list_and_map_filter_by_evo(member_client, member, tree):
    submit(research_text("Raumfahrt", "20.000", research=("Internet",), evo=2), member)

    def names(params):
        groups = member_client.get(reverse("tech_list"), params).context["groups"]
        return {i.name for g in groups for c in g["categories"] for i in c["items"]}

    response = member_client.get(reverse("tech_list"))
    assert response.context["evos"] == [1, 2]
    assert names({"evo": "2"}) == {"Raumfahrt"}
    evo1 = names({"evo": "1"})
    assert {PORNO, "Internet"} <= evo1 and "Raumfahrt" not in evo1 and "Universität" not in evo1
    assert "Universität" in names({"evo": "ohne"})
    assert "Raumfahrt" not in names({"evo": "ohne"})

    graph = member_client.get(reverse("tech_graph"), {"evo": "2"}).content.decode()
    assert '<option value="2" selected>' in graph


def test_buildable_is_computed_from_owned_research(member_client, member, tree):
    uni = TechItem.objects.get(name="Universität")
    computer = TechItem.objects.get(name="Computertechnik")
    submit(building_text("Werft", "Eisen: 1.000"), member)  # no known requirements
    werft = TechItem.objects.get(name="Werft")

    assert uni.pk not in buildable_ids(set())
    owned = {computer.pk}
    buildable = buildable_ids(owned)
    assert uni.pk in buildable
    assert werft.pk not in buildable  # requirements unknown
    assert not TechItem.objects.filter(pk__in=buildable, kind=TechItem.Kind.RESEARCH).exists()
    assert not TechItem.objects.filter(pk__in=buildable, is_placeholder=True).exists()
    assert uni.pk not in buildable_ids(owned | {uni.pk})  # owned is not buildable

    OwnedTech.objects.create(user=member, item=computer)
    listed = member_client.get(reverse("tech_list"), {"status": "baubar"}).context["groups"]
    assert [i.name for g in listed for c in g["categories"] for i in c["items"]] == ["Universität"]
    assert member_client.get(reverse("tech_detail", args=[uni.slug])).context["is_buildable"]
    nodes = member_client.get(reverse("tech_graph_json"), {"focus": uni.slug}).json()["nodes"]
    assert {n["label"] for n in nodes if n["buildable"]} == {"Universität"}
    assert not OwnedTech.objects.filter(item=uni).exists()  # nothing is stored


def test_costs_per_level_and_per_unit_on_the_detail_page(member, member_client):
    from tests.test_tech_parser import _level_building

    submit(_level_building("0 / 8", "Eisen: 50.000Stahl: 25.000Credits: 1.000"), member)
    submit(_level_building("1 / 8", "Eisen: 50.000VV4A: 15.000Credits: 20.000"), member)
    item = TechItem.objects.get(name="Kolonisationszentrum")
    assert item.attributes["level_costs"]["2"]["costs"]["VV4A"] == 15000
    page = member_client.get(item.get_absolute_url()).content.decode()
    assert 'id="level-select"' in page and "Stufe" in page
    assert "15.000" in page and "Kosten für Stufe 3 noch unbekannt" in page


def test_base_costs_misread_from_a_later_level_are_fixed(member):
    from tests.helpers import fixture_text
    from tests.test_tech_parser import _level_building

    # an old misread: the costs of level 2 stored as the base costs
    level2 = (
        "Eisen: 50.000Stahl: 25.000VV4A: 15.000Chemie: 75.000Eis: 5.000Wasser: 5.000Energie: 100.000Credits: 20.000"
    )
    submit(_level_building("0 / 8", level2), member)
    item = TechItem.objects.get(name="Kolonisationszentrum")
    assert item.costs.count() == 8
    # a page that shows them as level 2 drops them
    submit(fixture_text("buildings_next_level_2026-12-28.txt"), member)
    item.refresh_from_db()
    assert item.costs.count() == 0
    assert item.attributes["level_costs"]["2"]["costs"]["VV4A"] == 15000
    # a page of level 0 brings the right ones
    submit(_level_building("0 / 8", "Eisen: 50.000Stahl: 25.000Chemie: 25.000Credits: 1.000"), member)
    item.refresh_from_db()
    assert {c.resource.name: c.amount for c in item.costs.select_related("resource")}["Eisen"] == 50000
    assert not item.costs.filter(amount=15000).exists()
