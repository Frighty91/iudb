"""Universe: galaxy map, solar systems, rankings, diplomacy, player list and planet reservations."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import SiteSettings
from ingest.models import Paste
from ingest.parsers.base import detect
from ingest.parsers.highscore import HighscoreParser
from ingest.services import process, submit
from scans.models import Planet
from universe.models import Alliance, Occupation, PlanetEvent, Player, PlayerScore, Reservation, SolarSystem

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

MAP = "galaxy_map_2026-12-09.txt"
SYSTEM = "galaxy_system_2026-12-09.txt"
TYPES = "galaxy_system_types_2026-12-09.txt"
OWN = "galaxy_system_own_2026-12-10.txt"
GATE = "galaxy_stargate_2026-12-09.txt"
PLAYERS = "highscore_players_2026-12-09.txt"
ALLIANCES = "highscore_alliances_2026-12-09.txt"
DIPLOMACY = "diplomacy_2026-12-09.txt"


def parse(name):
    text = fixture_text(name)
    parser = detect(text)
    return parser.key, parser.parse(text)


def backdate(result, days):
    """Make a paste look older, then process it again (as ``reparse`` would)."""
    paste = result.paste
    Paste.objects.filter(pk=paste.pk).update(submitted_at=timezone.now() - timedelta(days=days))
    paste.refresh_from_db()
    return process(paste)


def system_text(owner_line="SpielerM\n[TAG]\nHomeworld\n1.066"):
    text = fixture_text(SYSTEM)
    return text.replace("SpielerM\n[TAG]\nHomeworld\n1.066", owner_line)


# --- parsers ------------------------------------------------------------------------------------


def test_galaxy_map_parser():
    key, result = parse(MAP)
    assert key == "galaxy_map"
    (record,) = result.records
    data = record.data
    assert data["galaxy"] == 3 and len(data["systems"]) == 120
    by_number = {s["system"]: s for s in data["systems"]}
    assert by_number[1]["status"] == "unknown"
    assert by_number[102]["status"] == "stargate"
    assert by_number[84]["features"] == ["Gelber Nebel"]
    assert by_number[114]["features"] == ["Grüner Nebel"]
    assert by_number[42]["own_planets"] == 1 and by_number[42]["features"] == []
    assert sum(s["status"] == "discovered" for s in data["systems"]) == 38
    assert not record.warnings


def test_solar_system_parser():
    key, result = parse(SYSTEM)
    assert key == "galaxy_system"
    (record,) = result.records
    data = record.data
    assert (data["galaxy"], data["system"], data["position_count"]) == (3, 42, 10)
    assert len(data["planets"]) == 10
    home = data["planets"][2]
    assert home == {
        "position": 3,
        "planet_type": "Gesteinsplanet",
        "object_type": "Heimatplanet",
        "owner": "SpielerM",
        "alliance_tag": "TAG",
        "alliance_rank": None,
        "planet_name": "Homeworld",
        "points": 1066,
    }
    assert all(not p["owner"] for p in data["planets"] if p["position"] != 3)
    assert not record.warnings


def test_solar_system_parser_ship_count_and_rank():
    """Own planet with stationed ships ("8", "1") and the alliance rank "(HC)" after the tag."""
    key, result = parse(OWN)
    assert key == "galaxy_system"
    (record,) = result.records
    data = record.data
    assert (data["galaxy"], data["system"]) == (3, 42)
    assert len(data["planets"]) == 10
    assert data["planets"][7] == {
        "position": 8,
        "planet_type": "Gesteinsplanet",
        "object_type": "Heimatplanet",
        "owner": "SpielerM",
        "alliance_tag": "TAG",
        "alliance_rank": "hc",
        "planet_name": "Homeworld",
        "points": 1066,
    }
    assert [p["planet_type"] for p in data["planets"]][8:] == ["Gesteinsplanet", "Eisplanet"]
    assert all(not p["owner"] for p in data["planets"] if p["position"] != 8)
    assert not record.warnings


def test_solar_system_parser_planet_types_and_stargate():
    _, result = parse(TYPES)
    types = [p["planet_type"] for p in result.records[0].data["planets"]]
    assert types[:5] == ["Elektrosturm", "Asteroidenfeld", "Gesteinsplanet", "Gravitative Anomalie", "Eisplanet"]
    _, result = parse(GATE)
    data = result.records[0].data
    assert data["kind"] == "stargate" and data["planets"] == [] and data["system"] == 102


def test_highscore_parsers():
    key, result = parse(PLAYERS)
    assert key == "highscore"
    data = result.records[0].data
    assert data["category"] == "total" and data["complete"] and len(data["players"]) == 118
    first, second = data["players"][:2]
    assert first == {"rank": 1, "name": "Spieler001", "tag": "ALC", "alliance_rank": "hp", "points": 4456}
    assert second["name"] == "SpielerA" and second["tag"] == "TAG"
    lone = next(p for p in data["players"] if p["name"] == "Spieler005")
    assert lone["tag"] == "" and lone["points"] == 2096
    member = next(p for p in data["players"] if p["name"] == "SpielerN")
    assert member["tag"] == "TAG" and member["alliance_rank"] == ""
    # the game marks the own row with "Du" glued to the name
    own = next(p for p in data["players"] if p.get("is_self"))
    assert (own["rank"], own["name"]) == (22, "SpielerM")
    assert not any(p["name"].endswith("Du") for p in data["players"])
    assert not result.warnings and not result.records[0].warnings


def test_highscore_ambiguous_self_marker_keeps_names():
    text = fixture_text(PLAYERS).replace("	Spieler005	", "	KuDu	")
    result = HighscoreParser().parse(text)
    record = result.records[0]
    names = [p["name"] for p in record.data["players"]]
    assert "SpielerMDu" in names and "KuDu" in names
    assert not any(p.get("is_self") for p in record.data["players"])
    assert "Mehrere Namen enden auf „Du“" in record.warnings[0]

    _, result = parse(ALLIANCES)
    alliances = result.records[0].data["alliances"]
    assert len(alliances) == 15
    assert alliances[1] == {
        "rank": 2,
        "tag": "TAG",
        "name": "Testallianz",
        "members": 14,
        "points": 20534,
        "avg_points": 1467,
    }


def test_diplomacy_parser():
    key, result = parse(DIPLOMACY)
    assert key == "diplomacy"
    data = result.records[0].data
    assert data["complete"]
    assert [(r["tag"], r["status"]) for r in data["relations"]] == [("ALC", "nap"), ("ALA", "nap")]
    assert data["relations"][0]["since"].startswith("2026-11-18T05:49")


# --- handlers -----------------------------------------------------------------------------------


def test_system_paste_stores_owners(member):
    result = submit(fixture_text(SYSTEM), member)
    assert result.paste.result[0]["status"] == "created"
    system = SolarSystem.objects.get(galaxy=3, system=42)
    assert system.discovered and system.position_count == 10 and system.scanned_by == member
    assert Planet.objects.filter(galaxy=3, system=42).count() == 10
    home = Occupation.objects.get(planet__galaxy=3, planet__system=42, planet__position=3)
    assert home.owner.name == "SpielerM" and home.owner.alliance.tag == "TAG" and home.points == 1066
    assert Planet.objects.get(galaxy=3, system=42, position=3).object_type == "Heimatplanet"
    assert Occupation.objects.filter(owner__isnull=True).count() == 9


def test_system_paste_with_ship_count_stores_owner_and_rank(member):
    submit(fixture_text(OWN), member)
    home = Occupation.objects.get(planet__galaxy=3, planet__system=42, planet__position=8)
    assert (home.owner.name, home.planet_name, home.points) == ("SpielerM", "Homeworld", 1066)
    assert home.owner.alliance.tag == "TAG" and home.owner.alliance_rank == "hc"
    assert Planet.objects.get(galaxy=3, system=42, position=8).planet_type == "Gesteinsplanet"


def test_owner_change_creates_event_and_old_paste_does_not_override(member):
    first = submit(fixture_text(SYSTEM), member)
    backdate(first, 3)
    submit(system_text("Spieler007\n[ALA]\nKolonie\n50"), member)
    occupation = Occupation.objects.get(planet__galaxy=3, planet__system=42, planet__position=3)
    assert occupation.owner.name == "Spieler007"
    (event,) = PlanetEvent.objects.all()
    assert (event.kind, event.old_owner, event.new_owner) == ("changed", "SpielerM", "Spieler007")

    process(first.paste)  # reparse of the older view
    occupation.refresh_from_db()
    assert occupation.owner.name == "Spieler007"
    assert first.paste.result[0]["status"] == "skipped"
    assert PlanetEvent.objects.count() == 1


def test_galaxy_map_never_forgets_discoveries(member, make_user):
    submit(fixture_text(MAP), member)
    assert SolarSystem.objects.filter(galaxy=3).count() == 120
    assert SolarSystem.objects.filter(galaxy=3, discovered=True).count() == 39
    gate = SolarSystem.objects.get(galaxy=3, system=102)
    assert gate.kind == "stargate" and gate.discovered
    assert SolarSystem.objects.get(galaxy=3, system=84).feature == "Gelber Nebel"
    other = make_user("anderer")
    text = fixture_text(MAP).replace("3-84\n✧ Entdeckt", "3-84\n· Unbekannt")
    submit(text, other)
    assert SolarSystem.objects.get(galaxy=3, system=84).discovered


def test_rankings_update_players_and_alliances(member):
    submit(fixture_text(SYSTEM), member)
    submit(fixture_text(PLAYERS), member)
    submit(fixture_text(ALLIANCES), member)
    assert Player.objects.count() == 118  # SpielerM from the system view is the same player
    top = Player.objects.get(name="Spieler001")
    assert (top.rank, top.points, top.alliance.tag, top.alliance_rank) == (1, 4456, "ALC", "hp")
    assert PlayerScore.objects.filter(category="total").count() == 118
    assert Player.objects.get(name="Spieler005").alliance is None
    own = Alliance.objects.get(tag="TAG")
    assert (own.name, own.member_count, own.points, own.rank) == ("Testallianz", 14, 20534, 2)
    assert Alliance.objects.count() == 15


def test_ranking_removes_player_created_from_self_marker(member):
    stale = Player.objects.create(name="SpielerMDu", rank=22)
    submit(fixture_text(PLAYERS), member)
    assert not Player.objects.filter(pk=stale.pk).exists()
    assert Player.objects.get(name="SpielerM").rank == 22


def test_diplomacy_needs_manager(member, admin_user):
    result = submit(fixture_text(DIPLOMACY), member)
    assert result.paste.result[0]["status"] == "skipped"
    assert not Alliance.objects.exclude(status="").exists()

    old_war = Alliance.objects.create(tag="ALZ", status="war", status_updated_at=timezone.now() - timedelta(days=5))
    Paste.objects.all().delete()
    result = submit(fixture_text(DIPLOMACY), admin_user)
    assert result.paste.result[0]["status"] == "updated"
    assert set(Alliance.objects.filter(status="nap").values_list("tag", flat=True)) == {"ALA", "ALC"}
    old_war.refresh_from_db()
    assert old_war.status == ""  # complete list: the war has ended


# --- reservations -------------------------------------------------------------------------------


@pytest.fixture
def free_planet(member):
    submit(fixture_text(SYSTEM), member)
    return Planet.objects.get(galaxy=3, system=42, position=5)


def test_member_reserves_free_planet(member_client, member, free_planet, make_user):
    url = reverse("reservation_create")
    response = member_client.post(url, {"planet": free_planet.pk, "note": "für Kolonie 2"})
    assert response.status_code == 302
    reservation = Reservation.objects.get()
    assert reservation.user == member and reservation.is_active
    expected = timezone.now() + timedelta(days=SiteSettings.load().reservation_days)
    assert abs((reservation.expires_at - expected).total_seconds()) < 60

    other = make_user("zweiter")
    member_client.force_login(other)
    member_client.post(url, {"planet": free_planet.pk})
    assert Reservation.objects.count() == 1  # already reserved
    member_client.post(reverse("reservation_release", args=[reservation.pk]))
    reservation.refresh_from_db()
    assert reservation.is_active  # not their reservation


def test_occupied_planet_cannot_be_reserved(member_client, free_planet):
    home = Planet.objects.get(galaxy=3, system=42, position=3)
    member_client.post(reverse("reservation_create"), {"planet": home.pk})
    assert not Reservation.objects.exists()


def test_guest_cannot_reserve(client, guest, free_planet):
    client.force_login(guest)
    response = client.post(reverse("reservation_create"), {"planet": free_planet.pk})
    assert response.status_code == 403


def test_colonising_ends_reservation(member, free_planet):
    reservation = Reservation.objects.create(
        planet=free_planet,
        user=member,
        created_by=member,
        expires_at=timezone.now() + timedelta(days=7),
    )
    Reservation.objects.filter(pk=reservation.pk).update(created_at=timezone.now() - timedelta(hours=1))
    text = fixture_text(SYSTEM)
    rows = text.split("\n5\n", 1)
    rows[1] = rows[1].replace("—\nUnbesetzt\n—\n—\n—", "Kolonie\nSpieler009\n[ALB]\nNeuland\n10", 1)
    result = submit("\n5\n".join(rows), member)
    assert "Reservierung" in result.paste.result[0]["message"]
    reservation.refresh_from_db()
    assert not reservation.is_active and reservation.release_reason == "besiedelt von Spieler009"
    assert PlanetEvent.objects.get().kind == "colonized"


def test_manager_reserves_for_others_and_releases(client, make_user, free_planet):
    hc = make_user("SpielerG")
    hc.game_rank = "hc"
    hc.save()
    target = make_user("SpielerD")
    client.force_login(hc)
    client.post(reverse("reservation_create"), {"planet": free_planet.pk, "user": target.pk})
    reservation = Reservation.objects.get()
    assert reservation.user == target and reservation.created_by == hc
    client.post(reverse("reservation_release", args=[reservation.pk]))
    reservation.refresh_from_db()
    assert not reservation.is_active


# --- views --------------------------------------------------------------------------------------


@pytest.fixture
def universe(member, admin_user):
    for name in (MAP, SYSTEM, TYPES, GATE, PLAYERS, ALLIANCES):
        submit(fixture_text(name), member)
    submit(fixture_text(DIPLOMACY), admin_user)
    site = SiteSettings.load()
    site.alliance_tag = "TAG"
    site.save()


def test_overview_and_system_pages(member_client, universe):
    body = member_client.get(reverse("universe_overview")).content.decode()
    assert "Galaxie 3" in body and "Sternentor" in body
    response = member_client.get(reverse("system_detail", args=[3, 42]))
    body = response.content.decode()
    assert "SpielerM" in body and "dip-own" in body and "reservieren" in body
    assert member_client.get(reverse("system_detail", args=[3, 102])).status_code == 200
    assert member_client.get(reverse("system_detail", args=[9, 9])).status_code == 404


def test_political_map(member_client, universe):
    body = member_client.get(reverse("universe_overview"), {"ansicht": "politik"}).content.decode()
    assert 'class="sys pol-own' in body and "andere besiedelt" in body
    assert "age-fresh" not in body.split('<div class="tm-legend')[0]
    body = member_client.get(reverse("universe_overview"), {"ansicht": "quatsch"}).content.decode()
    assert "pol-own" not in body.split('<div class="tm-legend')[0]


def test_statistics(member_client, universe):
    response = member_client.get(reverse("universe_statistics"))
    assert response.status_code == 200
    galaxies = {g["number"]: g for g in response.context["galaxies"]}
    colonies = Occupation.objects.filter(owner__isnull=False)
    g3 = galaxies[3]
    assert g3["colonies"] == colonies.filter(planet__galaxy=3).count() > 0
    assert g3["known"] >= g3["viewed"] >= 1 and g3["size"] >= g3["known"]
    assert g3["known_pct"] == round(100 * g3["known"] / g3["size"], 1)
    alliances = response.context["alliances"]
    assert sum(row["colonies"] for row in alliances) == colonies.count()
    assert round(sum(row["colony_pct"] for row in alliances)) == 100
    own = next(row for row in alliances if row["dip"] == "own")
    assert own["alliance"].tag == "TAG" and own["per_galaxy"]
    assert "Statistik" in response.content.decode()


def test_member_planets(member_client, make_user, universe):
    owner = Occupation.objects.filter(owner__isnull=False).select_related("owner", "planet").first()
    user = make_user(owner.owner.name.upper())  # matched case-insensitively
    make_user("ohneplanet")
    response = member_client.get(reverse("member_planets"))
    rows = dict((member.username, planets) for member, planets in response.context["rows"])
    assert owner.planet.coords in [o.planet.coords for o in rows[user.username]]
    assert rows["ohneplanet"] == []
    assert "kein Planet bekannt" in response.content.decode()


def test_statistics_empty(member_client):
    body = member_client.get(reverse("universe_statistics")).content.decode()
    assert "Noch keine Galaxiedaten" in body and "Noch keine Kolonien" in body


def test_political_state_priority():
    from universe.views import political_state

    assert political_state({"nap", "war", "own"}, 3) == "war"
    assert political_state({"ally", "nap"}, 2) == "ally"
    assert political_state(set(), 1) == "neutral"
    assert political_state(set(), 0) == ""


def test_player_list_filters(member_client, universe):
    url = reverse("player_list")
    body = member_client.get(url).content.decode()
    assert body.index("Spieler001") < body.index("Spieler003")
    body = member_client.get(url, {"status": "own"}).content.decode()
    assert "SpielerA" in body and "Spieler001" not in body
    body = member_client.get(url, {"status": "nap"}).content.decode()
    assert "Spieler001" in body and "SpielerA" not in body
    body = member_client.get(url, {"q": "spielerm", "sort": "planets"}).content.decode()
    assert "SpielerM" in body and "3:42:3" in body
    response = member_client.get(url, {"q": "spielerm"}, HTTP_HX_REQUEST="true")
    assert "<html" not in response.content.decode() and "SpielerM" in response.content.decode()
    player = Player.objects.get(name="SpielerM")
    assert "Homeworld" in member_client.get(reverse("player_detail", args=[player.pk])).content.decode()


def test_alliance_pages_and_status_permissions(member_client, member, universe, make_user, client):
    body = member_client.get(reverse("alliance_list")).content.decode()
    assert "Testallianz" in body and "NAP" in body
    target = Alliance.objects.get(tag="ALB")
    assert member_client.get(reverse("alliance_detail", args=[target.pk])).status_code == 200
    url = reverse("alliance_status", args=[target.pk])
    assert member_client.post(url, {"status": "war"}).status_code == 403
    hp = make_user("SpielerA")
    hp.game_rank = "hp"
    hp.save()
    client.force_login(hp)
    client.post(url, {"status": "war", "status_note": "seit Überfall"})
    target.refresh_from_db()
    assert target.status == "war" and target.status_note == "seit Überfall"


def test_scan_list_occupancy_filter(member_client, member, universe):
    submit(fixture_text("synthetic_geo_report_new.txt"), member)
    planet = Planet.objects.filter(latest_geoscan__isnull=False).first()
    url = reverse("scan_list")
    assert planet.coords in member_client.get(url, {"occupancy": "free"}).content.decode()
    assert planet.coords not in member_client.get(url, {"occupancy": "taken"}).content.decode()
    Reservation.objects.create(planet=planet, user=member, created_by=member, expires_at=timezone.now() + timedelta(1))
    body = member_client.get(url).content.decode()
    assert "★ mitglied" in body
    assert planet.coords not in member_client.get(url, {"occupancy": "unreserved"}).content.decode()
    assert "reserviert" in member_client.get(planet.get_absolute_url()).content.decode()


def test_player_list_and_transfer_ranking_share_one_menu_entry(member_client):
    home = member_client.get(reverse("home")).content.decode()
    assert f'href="{reverse("transfer_ranking")}"' not in home
    players = member_client.get(reverse("player_list")).content.decode()
    ranking = member_client.get(reverse("transfer_ranking")).content.decode()
    for html in (players, ranking):
        assert reverse("player_list") in html and reverse("transfer_ranking") in html


def test_player_list_sorts_by_first_planet_coordinates(member_client, make_user):
    def owns(name, *coords, home=None):
        player = Player.objects.create(name=name)
        for galaxy, system, position in coords:
            object_type = "Heimatplanet" if (galaxy, system, position) == home else "Kolonie"
            planet = Planet.objects.create(galaxy=galaxy, system=system, position=position, object_type=object_type)
            Occupation.objects.create(planet=planet, owner=player, seen_at=timezone.now())

    owns("SpielerC", (2, 1, 1))
    owns("SpielerA", (3, 5, 2), (1, 40, 7))
    owns("SpielerB", (1, 40, 3))
    Player.objects.create(name="SpielerOhne")
    # a member is sorted by the home planet from his profile, not by his lowest planet
    owns("MitgliedH", (1, 1, 1), (2, 5, 5))
    user = make_user("mitgliedh")
    user.home_planet = "2:5:5"
    user.save(update_fields=["home_planet"])
    # a non-member is sorted by the planet whose object is "Heimatplanet" in the system view
    owns("SpielerD", (1, 2, 2), (3, 1, 1), home=(3, 1, 1))
    body = member_client.get(reverse("player_list"), {"sort": "coords"}).content.decode()
    names = ("SpielerB", "SpielerA", "SpielerC", "MitgliedH", "SpielerD", "SpielerOhne")
    order = [body.index(name) for name in names]
    assert order == sorted(order)
    assert 'class="sort-active">Koordinaten' in body


def test_player_list_lists_planets_one_by_one(member_client):
    player = Player.objects.create(name="SpielerP", points=500)
    other = Player.objects.create(name="SpielerQ", points=900)
    for owner, (galaxy, system, position), object_type, points in [
        (player, (3, 5, 2), "Heimatplanet", 1234),
        (player, (1, 40, 7), "Kolonie", 56),
        (other, (2, 1, 1), "Heimatplanet", 300),
    ]:
        planet = Planet.objects.create(galaxy=galaxy, system=system, position=position, object_type=object_type)
        Occupation.objects.create(planet=planet, owner=owner, points=points, seen_at=timezone.now())
    url = reverse("player_list")
    # by coordinates: every planet on its own row, sorted by that planet, not by the home planet
    body = member_client.get(url, {"per_planet": "on", "sort": "coords"}).content.decode()
    order = [body.index(coords) for coords in ("1:40:7", "2:1:1", "3:5:2")]
    assert order == sorted(order)
    assert "3 Planeten" in body and body.count(">SpielerP</a>") == 2
    # other sorts still go by the owner
    body = member_client.get(url, {"per_planet": "on", "sort": "points"}).content.decode()
    assert body.index("2:1:1") < body.index("1:40:7") < body.index("3:5:2")
    assert "Planeten in Galaxie" not in body
    # the column "Planeten" shows the planet points and sorts by them
    body = member_client.get(url, {"per_planet": "on", "sort": "planets"}).content.decode()
    assert "Planetenpunkte" in body and "1.234" in body
    assert body.index("3:5:2") < body.index("2:1:1") < body.index("1:40:7")
    # without the checkbox each player is one row
    body = member_client.get(url, {"sort": "coords"}).content.decode()
    assert body.count(">SpielerP</a>") == 1


GLUED = "galaxy_system_joined_2026-12-21.txt"


def test_system_with_glued_cells():
    """Copy from 2026-12-21: table cells glued together, "Weiter›" in one line."""
    key, result = parse(GLUED)
    assert key == "galaxy_system"
    record = next(r for r in result.records if r.kind == "galaxy_system")
    assert record.warnings == []
    data = record.data
    assert (data["galaxy"], data["system"], data["position_count"]) == (3, 77, 10)
    assert data["center"] == "STELLARES SYSTEM"
    assert len(data["planets"]) == 10
    assert data["planets"][0] == {
        "position": 1,
        "planet_type": "Gesteinsplanet",
        "object_type": "Kolonie",
        "owner": "SpielerA",
        "alliance_tag": "AllyB",
        "alliance_rank": "hc",
        "planet_name": "Eisblume",
        "points": 2,
    }
    assert data["planets"][1]["planet_type"] == "Nichts" and not data["planets"][1]["owner"]
    assert [p["planet_type"] for p in data["planets"][2:]] == [
        "Gesteinsplanet",
        "Gesteinsplanet",
        "Asteroidenfeld",
        "Elektrosturm",
        "Gesteinsplanet",
        "Gasriese",
        "Gasriese",
        "Asteroidenfeld",
    ]
    assert not any(p["owner"] for p in data["planets"][1:])


def test_glued_cells_without_tag_and_with_big_points():
    from ingest.parsers.galaxy import SolarSystemParser

    text = (
        "Sonnensystem 3-5\nWeiter›\nZentralstern\nSTELLARES SYSTEM\nSystem 3-5\n2 Himmelskörperpositionen\n"
        "PlanetPlanetentypObjekttypNameAllianztagPlanetennamePunkteAktionen\n"
        "1\nEisplanetHeimatplanet\nSpielerC\n—\nKältepol1.066\nFlotte versenden\n"
        "2\nGasriese—Unbesetzt———\nFlotte versenden\n"
    )
    planets = SolarSystemParser().parse(text).records[0].data["planets"]
    assert planets[0]["owner"] == "SpielerC" and planets[0]["alliance_tag"] == ""
    assert (planets[0]["planet_name"], planets[0]["points"]) == ("Kältepol", 1066)
    assert planets[1]["owner"] == ""


def test_planet_status_finds_active_planet_by_name_in_system_table(member):
    from ingest.parsers.planet_status import parse_status

    data = parse_status(fixture_text(GLUED))
    assert (data["active_object_type"], data["active_planet_name"]) == ("Kolonie", "Eisblume")
    assert (data["galaxy"], data["system"], data["position"]) == (3, 77, 1)
    from economy.models import PlanetStatus

    result = submit(fixture_text(GLUED), member)
    labels = [entry["label"] for entry in result.paste.result]
    assert "Planetenstatus 3:77:1" in labels
    assert PlanetStatus.objects.get(user=member).coords == "3:77:1"


def test_same_system_from_pc_and_phone_gives_the_same_table():
    """Copies of 2026-12-21 from one account: PC with sidebar, phone without "AKTIVER PLANET"."""
    tables = []
    for name in ("galaxy_system_pc_2026-12-21.txt", "galaxy_system_handy_2026-12-21.txt", GLUED):
        key, result = parse(name)
        assert key == "galaxy_system"
        record = next(r for r in result.records if r.kind == "galaxy_system")
        assert record.warnings == []
        assert record.data["center"] == "STELLARES SYSTEM"
        tables.append(record.data["planets"])
    assert tables[0] == tables[1] == tables[2]
