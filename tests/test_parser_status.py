"""Allianz → Parserstände: newest pastes per member and planet, colours by age."""

from datetime import timedelta
from pathlib import Path

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import SiteSettings
from economy.models import PlanetStatus
from economy.views import age_color, buildings_complete, economy_page, research_complete
from ingest.models import Paste

FIXTURES = Path(__file__).parent / "fixtures"
BUILDINGS = (FIXTURES / "buildings_all_2026-12-09.txt").read_text(encoding="utf-8")
RESEARCH = (FIXTURES / "research_overview_2026-12-09.txt").read_text(encoding="utf-8")
# buildings page of 2026-12-29 (sidebar "3-97-5 Moep (Heimatwelt)", hidden buildings shown)
BUILDINGS_NEW = (FIXTURES / "buildings_dash_planet_2026-12-29.txt").read_text(encoding="utf-8")
# the same pages with hidden buildings / without the completed research
BUILDINGS_HIDDEN = BUILDINGS.replace("Ausgeblendete verbergen", "Ausgeblendete einblenden (2)")
RESEARCH_HIDDEN = "\n".join(line for line in RESEARCH.splitlines() if "✓ Abgeschlossen" not in line)

pytestmark = pytest.mark.django_db


def test_complete_pages():
    assert buildings_complete(BUILDINGS)
    assert buildings_complete(BUILDINGS_NEW)
    assert not buildings_complete(BUILDINGS_NEW.replace("Ausgeblendete verbergen", "Ausgeblendete einblenden"))
    assert not buildings_complete(BUILDINGS_HIDDEN)
    # a filter line about buildings is no switch for hidden ones
    assert buildings_complete(BUILDINGS + "\nNur baubare Gebäude anzeigen")
    assert research_complete(RESEARCH)
    assert not research_complete(RESEARCH_HIDDEN)


def test_age_color_steps():
    site = SiteSettings.load()
    now = timezone.now()
    assert age_color(now - timedelta(hours=2), site) == site.parser_age_color_1
    assert age_color(now - timedelta(hours=30), site) == site.parser_age_color_2
    assert age_color(now - timedelta(hours=100), site) == site.parser_age_color_3
    assert age_color(None, site) == ""


def _paste(user, key, text, ago_hours):
    paste = Paste.objects.create(raw_text=text, parser_key=key, status=Paste.Status.OK, submitted_by=user)
    Paste.objects.filter(pk=paste.pk).update(submitted_at=timezone.now() - timedelta(hours=ago_hours))
    return paste


def test_parser_status_page(member_client, member, make_user):
    make_user("SpielerB")
    _paste(member, "alliance_treasury", "Allianzkasse", 5)
    _paste(member, "building_info", BUILDINGS, 10)
    # newer, but with hidden buildings: does not count
    _paste(member, "building_info", BUILDINGS_HIDDEN, 1)
    _paste(member, "research_overview", RESEARCH_HIDDEN, 2)
    status_paste = _paste(member, "planet_status", "x", 3)
    PlanetStatus.objects.create(
        user=member,
        galaxy=3,
        system=42,
        position=3,
        planet_name="Homeworld",
        seen_at=timezone.now() - timedelta(hours=3),
        is_latest=True,
        paste=status_paste,
    )

    response = member_client.get(reverse("parser_status"))
    assert response.status_code == 200
    rows = {row["user"].username: row for row in response.context["rows"]}
    mine = rows[member.username]
    assert mine["treasury"] is not None
    assert len(mine["planets"]) == 1
    planet = mine["planets"][0]
    assert planet["coords"] == "3:42:3" and planet["name"] == "Homeworld"
    # the economy column needs the page "Wirtschaft"
    assert planet["economy"] is None
    # the complete buildings page from 10 hours ago, not the newer one with hidden buildings
    assert round((timezone.now() - planet["buildings"]["at"]).total_seconds() / 3600) == 10
    assert planet["research"] is None
    assert rows["SpielerB"]["planets"] == [] and rows["SpielerB"]["treasury"] is None
    assert "Parserstände" in response.content.decode()


def test_planet_from_stored_sidebar(member_client, member):
    # the sidebar of a phone copy without coordinates was stored for a planet (by name, amounts or by hand)
    text = "\n".join(line for line in BUILDINGS.splitlines() if "3:42:3" not in line)
    paste = _paste(member, "building_info", text, 4)
    PlanetStatus.objects.create(
        user=member,
        galaxy=5,
        system=7,
        position=2,
        planet_name="Kolonie",
        seen_at=timezone.now() - timedelta(hours=4),
        is_latest=True,
        paste=paste,
    )
    rows = {row["user"].username: row for row in member_client.get(reverse("parser_status")).context["rows"]}
    planet = rows[member.username]["planets"][0]
    assert planet["coords"] == "5:7:2" and planet["buildings"] is not None


def test_settings_colors(admin_client):
    url = reverse("admin_db_settings")
    page = admin_client.get(url)
    assert page.status_code == 200
    data = {k: v for k, v in page.context["form"].initial.items() if v is not None and not isinstance(v, bool)}
    data.update(
        parser_age_color_1="#00FF00",
        parser_age_hours_1=12,
        parser_age_color_2="#ffaa00",
        parser_age_hours_2=6,
        parser_age_color_3="#ff0000",
    )
    # stage 2 must be later than stage 1
    response = admin_client.post(url, data)
    assert response.status_code == 200 and SiteSettings.load().parser_age_hours_1 == 24
    data.update(parser_age_hours_2=48)
    response = admin_client.post(url, data)
    assert response.status_code == 302
    site = SiteSettings.load()
    assert (site.parser_age_color_1, site.parser_age_hours_1, site.parser_age_hours_2) == ("#00ff00", 12, 48)


def test_new_sidebar_counts(member_client, member):
    _paste(member, "building_info", BUILDINGS_NEW, 1)
    rows = {row["user"].username: row for row in member_client.get(reverse("parser_status")).context["rows"]}
    planet = rows[member.username]["planets"][0]
    assert planet["coords"] == "3:42:3" and planet["buildings"] is not None


def test_copy_without_coordinates_goes_to_the_only_planet(member_client, member):
    # research page whose sidebar lines ran together: no coordinates, "1 eigene Planeten"
    text = RESEARCH.replace("[3:42:3] Homeworld", "")
    status_paste = _paste(member, "planet_status", "x", 3)
    PlanetStatus.objects.create(
        user=member,
        galaxy=3,
        system=42,
        position=3,
        planet_name="Moep",
        seen_at=timezone.now() - timedelta(hours=3),
        is_latest=True,
        paste=status_paste,
    )
    _paste(member, "research_overview", text, 1)
    rows = {row["user"].username: row for row in member_client.get(reverse("parser_status")).context["rows"]}
    planet = rows[member.username]["planets"][0]
    assert planet["coords"] == "3:42:3" and planet["research"] is not None


def test_economy_column_is_the_economy_page(member_client, member):
    """Wirtschaft counts the page "Wirtschaft" ("Wirtschaftsübersicht von …"), not every sidebar."""
    sidebar = BUILDINGS.split("GEBÄUDEKOMPLEX")[0]
    page = sidebar + "PLANETENVERWALTUNG\nWirtschaft\nWirtschaftsübersicht von Homeworld\n💰 Gesamtwirtschaft\n"
    assert economy_page(page) and not economy_page(sidebar)
    _paste(member, "planet_status", sidebar, 1)
    rows = {row["user"].username: row for row in member_client.get(reverse("parser_status")).context["rows"]}
    assert rows[member.username]["planets"] == []
    _paste(member, "planet_status", page, 2)
    rows = {row["user"].username: row for row in member_client.get(reverse("parser_status")).context["rows"]}
    planet = rows[member.username]["planets"][0]
    assert planet["coords"] == "3:42:3" and planet["economy"] is not None
