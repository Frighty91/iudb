"""Genetics planner: point sums, requirements and genetics points from owned research."""

import pytest
from django.urls import reverse

from genetics.data import OPTIONS, OPTIONS_BY_KEY, TRAITS
from genetics.planner import evaluate, research_points
from techtree.models import OwnedTech, TechItem


def test_data_is_consistent():
    assert len(OPTIONS_BY_KEY) == len(OPTIONS)  # no duplicate keys
    for option in OPTIONS:
        for key in (*option.requires, *option.requires_any, *option.excludes):
            assert key in OPTIONS_BY_KEY, f"{option.key} references unknown {key}"
    for trait in TRAITS:
        defaults = [level for level in trait.levels if level.key == trait.default]
        assert len(defaults) == 1 and defaults[0].points == 0
        assert len({level.key for level in trait.levels}) == len(trait.levels)


def test_points_from_traits_and_options():
    plan = evaluate({"BB": "m10", "ISS": "p20", "IBS": "p10"}, ["MDP", "DJA"], available=25)
    assert plan.trait_points == 10 - 3 - 1
    assert plan.option_points == 4 + 2
    assert plan.used == 12 and plan.free == 13
    assert not plan.dropped


def test_unknown_values_fall_back_to_neutral():
    plan = evaluate({"MB": "p999", "XX": "p10"}, ["NOPE"], available=0)
    assert plan.levels["MB"] == "0"
    assert plan.used == 0 and plan.free == 0


def test_chain_requires_previous_step():
    plan = evaluate({}, ["IWMZ_1", "IWMZ_2"], available=25)
    assert plan.selected == set()
    assert len(plan.dropped) == 2
    plan = evaluate({}, ["IWMZ_0", "IWMZ_1", "IWMZ_2"], available=25)
    assert plan.selected == {"IWMZ_0", "IWMZ_1", "IWMZ_2"}
    assert plan.option_points == 18


def test_ikea_apprentice_and_master_exclude_each_other():
    plan = evaluate({}, ["LVI", "MDI", "LVI_RE", "MVI_CC"], available=25)
    assert plan.selected == {"LVI", "LVI_RE"}
    blocked = {state.option.key: state.blocked for state in plan.options}
    assert "Lehrling von Ikea" in blocked["MDI"]
    assert blocked["LVI_MA"] == ""  # needs apprentice or master: apprentice is there


def test_overspending_is_reported_not_capped():
    plan = evaluate({"IB": "m50"}, ["MDI"], available=25)
    assert plan.free == 25 - 20 - 9


def test_research_points_from_effects_or_default():
    sources = {"genetik": ("Genetik", 10), "genetik_v2": ("Genetik V2", 10)}
    assert research_points({"genetik": ["genetikpunkte: 12"], "genetik_v2": []}, sources) == 22
    assert research_points({"genetik": ["Genetikpunkte: +10"]}, sources) == 10


@pytest.mark.django_db
def test_page_counts_owned_research(member_client, member):
    gnome = TechItem.objects.create(
        name="Human Gnome Projekt", slug="human-gnome-projekt", game_id="human_gnome_projekt"
    )
    genetik = TechItem.objects.create(
        name="Genetik", slug="genetik", effects=["genetikpunkte: 10"], kind=TechItem.Kind.RESEARCH
    )
    OwnedTech.objects.create(user=member, item=gnome)
    OwnedTech.objects.create(user=member, item=genetik)
    response = member_client.get(reverse("genetics_planner"), {"BB": "m10", "o": ["MDP"]})
    assert response.status_code == 200
    assert response.context["from_research"] == 15
    assert response.context["plan"].free == 15 - 10 - 4
    html = response.content.decode()
    assert "Genetikplaner" in html and "Meister der Peitschen" in html


@pytest.mark.django_db
def test_manual_points_and_htmx_partial(member_client):
    response = member_client.get(reverse("genetics_planner"), {"punkte": "30"}, HTTP_HX_REQUEST="true")
    assert response.context["plan"].available == 30
    assert "<html" not in response.content.decode()


@pytest.mark.django_db
def test_navigation_links_to_planner(member_client):
    html = member_client.get(reverse("home")).content.decode()
    assert reverse("genetics_planner") in html
