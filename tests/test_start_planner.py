"""Goal planner (Planer → Zielplaner, code name start planner) behind its own permission."""

import json

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import Role
from ingest.parsers.building_info import parse_build_queue
from ingest.parsers.planet_status import parse_build_status, parse_research_status, parse_status
from ingest.services import submit
from universe.models import Alliance, Player

from .helpers import fixture_text

pytestmark = pytest.mark.django_db


def test_start_planner_needs_permission(member_client):
    assert member_client.get(reverse("start_planner")).status_code == 403
    html = member_client.get(reverse("planner")).content.decode()
    assert reverse("start_planner") not in html


def test_admin_sees_start_planner(admin_client):
    html = admin_client.get(reverse("planner")).content.decode()
    assert f'<a href="{reverse("start_planner")}">Zielplaner</a>' in html  # tab next to "Pfadplaner"
    response = admin_client.get(reverse("start_planner"))
    assert response.status_code == 200
    data = response.context["planner_data"]
    assert any(r["id"] == "kolonie_felsige_planeten" for r in data["R"])
    assert 'id="sp-data"' in response.content.decode()
    assert json.loads(json.dumps(data))  # serializable for json_script


def test_role_permission_grants_access(client, member):
    role = Role.objects.create(name="Planer", sort_order=9, can_use_start_planner=True)
    member.roles.add(role)
    client.force_login(member)
    assert client.get(reverse("start_planner")).status_code == 200


def test_permission_row_in_role_admin(admin_client):
    html = admin_client.get(reverse("admin_roles")).content.decode()
    assert "Planer: Zielplaner nutzen" in html


def test_build_queue_and_running_research_from_buildings_page():
    text = fixture_text("buildings_all_2026-12-09.txt")
    first, second = parse_build_queue(text)
    assert first["name"] == "Kraftwerk (atomar)" and first["status"] == "Im Bau"
    assert first["remaining_seconds"] == 19748 and first["finish"] == (13, 18, None, None, None)
    assert second["name"] == "kleines Stahlwerk" and second["status"] == "Warteschlange"
    assert second["remaining_seconds"] == 30548 and second["finish"] == (16, 18, None, None, None)
    research = parse_status(text)["research"]
    assert research == {"name": "Wo finde ich die besten Pornoseiten?", "fp_done": 4246.2, "fp_total": 9600.0}


def test_finish_time_wins_over_remaining_time():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from techtree.views import _hours_until_finished

    berlin = ZoneInfo("Europe/Berlin")
    tauchsieder = {"remaining_seconds": 20216, "finish": (1, 55, 23, 12, 2026)}
    energielager = {"remaining_seconds": 5816, "finish": (21, 55, None, None, None)}
    pasted = datetime(2026, 12, 22, 23, 0, tzinfo=berlin)  # copied at 20:18, pasted later
    assert _hours_until_finished(tauchsieder, pasted) == pytest.approx(2 + 55 / 60)
    assert _hours_until_finished(energielager, pasted) < 0  # finished meanwhile: counts as built
    assert _hours_until_finished({"remaining_seconds": 3600, "finish": None}, pasted) == 1


def test_snapshot_from_the_newest_buildings_page(admin_user, admin_client):
    assert admin_client.get(reverse("start_planner")).context["snapshot"] is None
    submit(fixture_text("buildings_all_2026-12-09.txt"), admin_user)
    response = admin_client.get(reverse("start_planner"))
    snapshot = response.context["snapshot"]
    assert snapshot["counts"]["kleine_eisenmine"] == 24
    assert snapshot["counts"]["kraftwerk_atomar"] == 2
    assert snapshot["counts"]["zelt"] == 5
    assert [q["id"] for q in snapshot["queue"]] == ["kraftwerk_atomar", "kleines_stahlwerk"]
    # the running research ends after 5353.8 FP at the page's 487.31 FP/h, counted from the copy;
    # depending on the time of day of the test run it is still running or already done
    running = snapshot["research"]
    if running:
        assert running["id"] == "beste_pornoseiten"
        assert running["left"] == pytest.approx(9600 - 4246.2)
        assert 0 < running["hours"] <= 5353.8 / 487.31 + 1e-6
    else:
        assert "beste_pornoseiten" in snapshot["done"]
    assert snapshot["st"]["energie"] == 9486
    rates = snapshot["rates"]
    assert (rates["stahl"], rates["wasser"]) == (80.0, 5.0)
    assert set(rates) <= {"stahl", "wasser", "eisen", "chemie", "eis", "energie"} and "eisen" in rates
    assert snapshot["sat"] == 100.0
    assert snapshot["satRate"] == pytest.approx(0.10)
    assert snapshot["creditsRate"] == 209
    assert snapshot["storage"] == {"chemie": 25000, "eis": 5000, "wasser": 5000, "energie": 25000}
    assert 'id="syncSnap"' in response.content.decode()
    assert 'id="sp-snapshot"' in response.content.decode()


def test_snapshot_only_from_own_pastes(admin_client, member):
    submit(fixture_text("buildings_all_2026-12-09.txt"), member)
    assert admin_client.get(reverse("start_planner")).context["snapshot"] is None


def test_queue_and_research_from_home_page():
    text = fixture_text("planet_overview_2026-12-21.txt")
    queues = parse_build_status(text)
    assert [e["name"] for e in queues[(3, 76, 10)]] == ["kleines Stahlwerk", "grosses Haus"]
    assert queues[(3, 76, 10)][0]["finish"] == (21, 12, None, 15, 20)
    assert queues[(3, 77, 1)][1] == {
        "slot": 2,
        "status": "Warteschlange",
        "name": "Energielager",
        "remaining_seconds": 24470,
        "finish": (21, 12, None, 19, 19),
    }
    research = parse_research_status(text)
    assert research["name"] == "verbesserte Bautechnik"
    assert research["fp_per_hour"] == 1178.91
    assert research["finish"] == (2026, 12, 22, 6, 24, 5)


def test_glued_home_page_cells():
    text = (
        "AUSBAUSTATUS\n3-97-5 · PlanetA\n"
        "Bauplatz 1kleines ForschungslaborIm BauFertig um 23.12., 09:55 Uhr02:44:05Abbruch×\n"
        "Bauplatz 2–Frei––\nSCHIFFSBAU\nFORSCHUNGSSTATUS\nAktuelle ForschungRobotik\n"
        "Forschungsfortschritt27.1 %\n8.140,1 / 30.000 FP\n350 FP/h\n"
        "Voraussichtliche Fertigstellung: 25.12.2026, 21:38:23\nPLANETENÜBERSICHT\n"
    )
    assert parse_build_status(text) == {
        (3, 97, 5): [
            {
                "slot": 1,
                "status": "Im Bau",
                "name": "kleines Forschungslabor",
                "remaining_seconds": 9845,
                "finish": (23, 12, None, 9, 55),
            }
        ]
    }
    research = parse_research_status(text)
    assert research["name"] == "Robotik" and research["fp_done"] == 8140.1
    assert research["finish"] == (2026, 12, 25, 21, 38, 23)


def test_newer_home_page_overrides_queue_time(admin_user, admin_client):
    submit(fixture_text("buildings_all_2026-12-09.txt"), admin_user)
    submit(fixture_text("planet_overview_2026-12-21.txt"), admin_user)
    snapshot = admin_client.get(reverse("start_planner")).context["snapshot"]
    # other planets on the home page: the queue stays the one of the buildings page; the research
    # "verbesserte Bautechnik" of the home page ended before this test ran
    assert snapshot["counts"]["kleine_eisenmine"] >= 24
    assert snapshot["research"] is None


def test_tech_tree_items_become_planner_targets():
    from techtree.models import Cost, Requirement, Resource, TechItem
    from techtree.start_planner import extend_planner_data

    base = {"R": [{"id": "bautechnik", "n": "Bautechnik", "fp": 250, "c": {}, "rr": [], "br": [], "g": 0}], "B": []}
    robotik = TechItem.objects.create(name="Robotik", slug="robotik", game_id="robotik", kind="research", fp=30000)
    known = TechItem.objects.create(name="Bautechnik", slug="bautechnik", game_id="bautechnik", kind="research", fp=250)
    Requirement.objects.create(item=robotik, requires=known, origin=robotik)
    mine = TechItem.objects.create(
        name="grosse Eisenmine",
        slug="grosse-eisenmine",
        game_id="grosse_eisenmine",
        kind="building",
        duration="8 Std.",
        effects=["+80 Eisen", "Betriebskosten: −5 Energie/h"],
        attributes={"workers": 5},
    )
    Requirement.objects.create(item=mine, requires=robotik, origin=mine)
    iron = Resource.objects.create(key="eisen", name="Eisen")
    Cost.objects.create(item=mine, resource=iron, amount=500)
    data = extend_planner_data(base)
    added_r = {r["id"]: r for r in data["R"]}
    added_b = {b["id"]: b for b in data["B"]}
    robotik_entry = added_r["robotik"]
    assert robotik_entry["fp"] == 30000 and robotik_entry["rr"] == ["bautechnik"] and robotik_entry["extra"]
    assert "bautechnik" in added_r and len([r for r in data["R"] if r["id"] == "bautechnik"]) == 1
    big_mine = added_b["grosse_eisenmine"]
    assert big_mine["c"] == {"eisen": 500} and big_mine["h"] == 8 and big_mine["p"] == 5
    assert big_mine["prod"] == {"eisen": 80} and big_mine["cons"] == {"energie": 5} and big_mine["rr"] == ["robotik"]


def test_admin_plans_for_another_member(admin_user, admin_client, member, client):
    submit(fixture_text("buildings_all_2026-12-09.txt"), member)
    response = admin_client.get(reverse("start_planner"), {"spieler": member.pk})
    assert response.context["planned"] == member
    assert response.context["snapshot"]["counts"]["kleine_eisenmine"] == 24  # the member's state
    html = response.content.decode()
    assert f'data-plan-for="{member.pk}"' in html and 'name="spieler"' in html
    assert f"Mit der Gebäudeübersicht von {member.username} abgleichen" in html
    own = admin_client.get(reverse("start_planner"))
    assert own.context["planned"] == admin_user and own.context["snapshot"] is None
    assert "data-plan-for" not in own.content.decode()


def test_members_cannot_plan_for_others(member, admin_user, client):
    role = Role.objects.create(name="Planer", sort_order=9, can_use_start_planner=True)
    member.roles.add(role)
    client.force_login(member)
    response = client.get(reverse("start_planner"), {"spieler": admin_user.pk})
    assert response.context["planned"] == member and response.context["players"] is None
    assert 'name="spieler"' not in response.content.decode()


def test_glued_building_queue():
    text = (
        "GEBÄUDEKOMPLEX\n"
        "BAUPLATZ 01Im BauEnergielager01:36:56 verbleibendAbbruch×Fertig um 21:55 Uhr\n"
        "BAUPLATZ 02WarteschlangeTauchsieder MK405:36:56 verbleibendAbbruch×Fertig um 01:55 Uhr (23.12.2026)\n"
        "BAUPLATZ 03Frei\n"
    )
    first, second = parse_build_queue(text)
    assert (first["name"], first["remaining_seconds"]) == ("Energielager", 5816)
    assert first["finish"] == (21, 55, None, None, None)
    assert (second["name"], second["status"]) == ("Tauchsieder MK4", "Warteschlange")
    assert second["remaining_seconds"] == 20216 and second["finish"] == (1, 55, 23, 12, 2026)


def test_buildings_page_names_match_the_planner():
    """Names as the game shows them on the buildings page (2026-12-23)."""
    from techtree.views import START_PLANNER_DATA

    data = json.loads(START_PLANNER_DATA.read_text(encoding="utf-8"))
    names = {n.lower() for b in data["B"] for n in [b["n"], *b.get("aka", [])]}
    for shown in ["Bauarbeitersiedlung aus Containern und einem Plumsklo", "Kleines Haus", "Tauchsieder MK4", "Park"]:
        assert shown.lower() in names


def test_alliance_tax_follows_the_alliance(admin_user, admin_client, member):
    html = admin_client.get(reverse("start_planner")).content.decode()
    assert 'id="inAlly" checked' in html and "data-in-alliance" not in html  # player unknown
    Player.objects.create(name=admin_user.username)
    assert 'data-in-alliance="0"' in admin_client.get(reverse("start_planner")).content.decode()
    Player.objects.create(name=member.username, alliance=Alliance.by_tag("AllyA", "AllyA"))
    response = admin_client.get(reverse("start_planner"), {"spieler": member.pk})
    assert response.context["in_alliance"] is True and 'data-in-alliance="1"' in response.content.decode()


def test_planner_state_saved_on_the_server(admin_user, admin_client, member):
    url = reverse("start_planner_state")
    first = admin_client.get(url)
    assert first.json() == {"updated": 0, "data": {}}
    assert "no-cache" in first["Cache-Control"]  # never answered from a browser cache
    data = {"iudb-startplaner-v3": '{"taxNow":"37"}', "iudb-startplaner-erledigt": "{}", "fremd": "x"}
    saved = admin_client.post(url, json.dumps({"data": data}), content_type="application/json").json()
    assert saved["updated"] > 0
    state = admin_client.get(url).json()
    assert state["data"] == {"iudb-startplaner-v3": '{"taxNow":"37"}', "iudb-startplaner-erledigt": "{}"}
    page = admin_client.get(reverse("start_planner")).content.decode()
    assert 'id="sp-state"' in page and "taxNow" in page and 'id="sp-dlgSave"' in page
    # a plan for another member is stored apart
    other = admin_client.get(url, {"spieler": member.pk}).json()
    assert other == {"updated": 0, "data": {}}
    bad = admin_client.post(url, "kein json", content_type="application/json")
    assert bad.status_code == 400


def test_planner_state_needs_permission(member_client):
    assert member_client.get(reverse("start_planner_state")).status_code == 403


def test_planner_calendar_subscription(admin_user, admin_client):
    events = [
        {"t": "2026-12-25T08:00:00+00:00", "k": "bau", "n": "Bau starten: kleine Eisenmine, Nr. 3"},
        {"t": "2026-12-25T09:30:00+00:00", "k": "leer", "n": "Bauschlange leer"},
        {"t": "kein Datum", "k": "bau", "n": "falsch"},
        {"t": "2026-12-25T10:00:00+00:00", "k": "fremd", "n": "falsch"},
    ]
    saved = admin_client.post(
        reverse("start_planner_calendar"), json.dumps({"events": events}), content_type="application/json"
    ).json()
    assert saved["count"] == 2 and saved["url"].startswith("webcal://")
    token = admin_user.planner_calendar.token
    assert saved["url"].endswith(reverse("start_planner_calendar_feed", args=[token]))
    # calendar apps fetch the feed without logging in
    client = Client()
    feed = client.get(reverse("start_planner_calendar_feed", args=[token]))
    assert feed.status_code == 200 and feed["Content-Type"].startswith("text/calendar")
    text = feed.content.decode()
    assert "BEGIN:VCALENDAR" in text and text.count("BEGIN:VEVENT") == 2 and text.count("BEGIN:VALARM") == 2
    assert "DTSTART:20261225T080000Z" in text and "SUMMARY:Bau starten: kleine Eisenmine\\, Nr. 3" in text
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    # the page shows the address on the own plan
    assert token in admin_client.get(reverse("start_planner")).content.decode()
    # a new address: the old one stops working
    new_url = admin_client.post(reverse("start_planner_calendar_reset")).json()["url"]
    assert token not in new_url
    assert client.get(reverse("start_planner_calendar_feed", args=[token])).status_code == 404
    assert client.get(reverse("start_planner_calendar_feed", args=["unbekannt"])).status_code == 404
    bad = admin_client.post(reverse("start_planner_calendar"), "kein json", content_type="application/json")
    assert bad.status_code == 400


def test_planner_calendar_needs_permission(member_client):
    url = reverse("start_planner_calendar")
    assert member_client.post(url, "{}", content_type="application/json").status_code == 403
    assert member_client.post(reverse("start_planner_calendar_reset")).status_code == 403


def test_planner_settings_taken_over_from_another_member(admin_user, admin_client, member):
    from techtree.models import PlannerState

    own = PlannerState.objects.create(
        user=member, player=member, data={"iudb-startplaner-v3": '{"taxNow":"12","labs":"20"}', "x": "y"}
    )
    made = PlannerState.objects.create(
        user=admin_user,
        player=member,
        data={f"iudb-startplaner-v3:{member.pk}": '{"labs":"25"}', f"iudb-startplaner-erledigt:{member.pk}": "{}"},
    )
    # own plan: the other members' plans for themselves (settings only)
    page = admin_client.get(reverse("start_planner"))
    assert page.context["copy_sources"] == [{"id": own.pk, "name": member.username, "full": False}]
    assert 'id="sp-copyOpen"' in page.content.decode()
    got = admin_client.get(reverse("start_planner_settings_from", args=[own.pk])).json()
    assert got["settings"] == {"taxNow": "12", "labs": "20"}
    assert got["values"] == {"iudb-startplaner-v3": '{"taxNow":"12","labs":"20"}'}
    # planning for the member: only the member's own plan, completely
    other = admin_client.get(reverse("start_planner"), {"spieler": member.pk})
    assert other.context["copy_sources"] == [
        {"id": own.pk, "name": f"eigene Planung von {member.username}", "full": True}
    ]
    # the member sees the plan the admin made for them and gets it under the plain keys
    member_page_sources = _sources_for(member)
    assert {"id": made.pk, "name": f"Planung von {admin_user.username} für dich", "full": True} in member_page_sources
    from techtree.views import _state_values

    assert _state_values(made) == {"iudb-startplaner-v3": '{"labs":"25"}', "iudb-startplaner-erledigt": "{}"}
    # someone else's plan for a third member is not readable
    third = PlannerState.objects.create(user=member, player=admin_user, data={})
    assert admin_client.get(reverse("start_planner_settings_from", args=[third.pk])).status_code == 404


def _sources_for(user):
    from techtree.views import _settings_sources

    return _settings_sources(user, user)


def test_planner_settings_from_needs_permission(member_client):
    assert member_client.get(reverse("start_planner_settings_from", args=[1])).status_code == 403


def test_goal_planner_v2_is_independent(admin_user, admin_client):
    import json

    from techtree.models import PlannerState

    url = reverse("start_planner_state")
    admin_client.post(
        url, json.dumps({"data": {"iudb-startplaner-v3": '{"labs":"30"}'}}), content_type="application/json"
    )
    page = admin_client.get(reverse("start_planner_v2"))
    assert page.status_code == 200 and "start-planner-v2.js" in page.content.decode()
    # the first opening starts with the goal planner's values under the V2 keys
    first = admin_client.get(url, {"v": "2"}).json()
    assert first["data"] == {"iudb-startplaner2-v3": '{"labs":"30"}'}
    # saving V2 keeps the goal planner's values, and the other way round
    admin_client.post(
        url + "?v=2", json.dumps({"data": {"iudb-startplaner2-v3": '{"labs":"10"}'}}), content_type="application/json"
    )
    admin_client.post(
        url, json.dumps({"data": {"iudb-startplaner-v3": '{"labs":"20"}'}}), content_type="application/json"
    )
    data = PlannerState.objects.get(user=admin_user, player=admin_user).data
    assert data["iudb-startplaner-v3"] == '{"labs":"20"}' and data["iudb-startplaner2-v3"] == '{"labs":"10"}'
    assert admin_client.get(url, {"v": "2"}).json()["data"] == {"iudb-startplaner2-v3": '{"labs":"10"}'}
    assert "iudb-startplaner2-v3" not in admin_client.get(url).json()["data"]


def test_goal_planner_result_is_kept_per_version(admin_user, admin_client):
    import json

    url = reverse("start_planner_result")
    assert admin_client.get(url, {"key": "abc"}).status_code == 204
    plan = {"end": 12.5, "events": [{"t": 1, "n": "Zelt"}]}
    response = admin_client.post(url, json.dumps({"key": "abc", "r": plan}), content_type="application/json")
    assert response.status_code == 200
    assert admin_client.get(url, {"key": "abc"}).json() == {"r": plan}
    # other inputs or the other version: nothing to reuse
    assert admin_client.get(url, {"key": "xyz"}).status_code == 204
    assert admin_client.get(url, {"key": "abc", "v": "2"}).status_code == 204
    bad = admin_client.post(url, json.dumps({"key": "", "r": plan}), content_type="application/json")
    assert bad.status_code == 400


def test_flexible_goal_planner_starts_from_v2(admin_user, admin_client):
    import json

    from techtree.models import PlannerState

    url = reverse("start_planner_state")
    admin_client.post(
        url, json.dumps({"data": {"iudb-startplaner-v3": '{"labs":"30"}'}}), content_type="application/json"
    )
    admin_client.post(
        url + "?v=2", json.dumps({"data": {"iudb-startplaner2-v3": '{"labs":"25"}'}}), content_type="application/json"
    )
    page = admin_client.get(reverse("start_planner_flex")).content.decode()
    assert "start-planner-flex.js" in page and "Flexibler Zielplaner" in page
    # the first opening starts with the values of V2 under its own keys
    assert admin_client.get(url, {"v": "3"}).json()["data"] == {"iudb-startplaner3-v3": '{"labs":"25"}'}
    admin_client.post(
        url + "?v=3", json.dumps({"data": {"iudb-startplaner3-v3": '{"labs":"12"}'}}), content_type="application/json"
    )
    data = PlannerState.objects.get(user=admin_user, player=admin_user).data
    assert data["iudb-startplaner-v3"] == '{"labs":"30"}' and data["iudb-startplaner2-v3"] == '{"labs":"25"}'
    v1 = admin_client.get(url).json()["data"]
    assert v1["iudb-startplaner-v3"] == '{"labs":"30"}' and "iudb-startplaner3-v3" not in v1
    assert admin_client.get(url, {"v": "2"}).json()["data"] == {"iudb-startplaner2-v3": '{"labs":"25"}'}


@pytest.mark.django_db
def test_flexible_goal_planner_gets_categories(admin_client):
    from techtree.models import TechItem
    from techtree.start_planner import planner_categories

    TechItem.objects.create(
        name="Robotik", slug="robotik", game_id="robotik", kind="research", fp=30000, category="Wissenschaft"
    )
    TechItem.objects.create(name="Ohne", slug="ohne", game_id="ohne", kind="research", fp=10)
    cats = planner_categories({"R": [], "B": []})
    assert "Wissenschaft" in cats.values() and len(cats) == 1
    # only the flexible planner gets them
    assert 'id="sp-cats"' in admin_client.get(reverse("start_planner_flex")).content.decode()
    assert 'id="sp-cats"' not in admin_client.get(reverse("start_planner_v2")).content.decode()


def test_saved_plans_are_shared_and_only_the_owner_deletes(client, admin_user, member):
    import json

    from techtree.models import SavedPlan

    url = reverse("start_planner_plans")
    role = Role.objects.create(name="Planer", sort_order=9, can_use_start_planner=True)
    member.roles.add(role)
    client.force_login(admin_user)
    body = {
        "title": "Kolonie schnell",
        "kind": "projekt",
        "data": {
            "rows": [{"k": "b", "id": "x", "n": 2}],
            "between": False,
            "settings": {"s_eisen": "500"},
            "extra": "weg",
        },
    }
    plan = client.post(url, json.dumps(body), content_type="application/json").json()["plan"]
    assert plan["owner"] == admin_user.username and plan["mine"] and plan["at"]
    assert plan["data"] == {"rows": [{"k": "b", "id": "x", "n": 2}], "between": False, "settings": {"s_eisen": "500"}}
    # the flow with its times, the building counts and the starting values come along (plain values only)
    body["data"].update(
        base={"zelt": 3, "bad": "x"},
        tl=[{"kind": "bau", "id": "x", "nr": 4, "a": 1767000000000, "h": 1.5, "x": {"no": 1}}],
        p0={"tax": "5", "steel": "0", "water": "100", "other": "weg"},
    )
    data = client.post(url, json.dumps(body), content_type="application/json").json()["plan"]["data"]
    assert data["base"] == {"zelt": 3}
    assert data["tl"] == [{"kind": "bau", "id": "x", "nr": 4, "a": 1767000000000, "h": 1.5}]
    assert data["p0"] == {"tax": "5", "steel": "0", "water": "100"}
    # saving the same title again overwrites the own plan
    body["kind"] = "liste"
    client.post(url, json.dumps(body), content_type="application/json")
    assert SavedPlan.objects.get().kind == "liste" and "settings" not in SavedPlan.objects.get().data
    # another member with goal planner access sees it, but may not delete it
    client.force_login(member)
    plans = client.get(url).json()["plans"]
    assert [p["title"] for p in plans] == ["Kolonie schnell"] and not plans[0]["mine"]
    delete = reverse("start_planner_plan_delete", args=[plans[0]["id"]])
    assert client.post(delete).status_code == 403
    assert SavedPlan.objects.exists()
    client.force_login(admin_user)
    assert client.post(delete).status_code == 200
    assert not SavedPlan.objects.exists()


def test_saved_plans_need_goal_planner_access_and_guests_only_load(client, member, guest):
    import json

    url = reverse("start_planner_plans")
    client.force_login(member)
    assert client.get(url).status_code == 403
    role = Role.objects.create(name="Planer", sort_order=9, can_use_start_planner=True)
    guest.roles.add(role)
    client.force_login(guest)
    assert client.get(url).status_code == 200
    body = {"title": "Gast", "kind": "einstellungen", "data": {"settings": {}}}
    assert client.post(url, json.dumps(body), content_type="application/json").status_code == 403


def test_flex_planner_stores_game_values_in_normal_view():
    """ "Jetzt im Spiel" is stored also in "Normal" and sent when the page is left (user, 2026-12-30)."""
    from django.conf import settings

    script = (settings.BASE_DIR / "core/static/iudb/js/start-planner-flex.js").read_text(encoding="utf-8")
    render = script[script.index("function render() {") :]
    assert render.index("saveValues();") < render.index("if (fxNormalView())")
    assert "touched(S.id); saveValues(); autoSave();" in script
    assert 'addEventListener("pagehide"' in script


def test_queue_with_more_than_a_day_left():
    """The second slot shows days ("1 T 02:35:58"); it was dropped, so the planner missed the queued
    building (user, 2026-12-30)."""
    text = (
        "AUSBAUSTATUS\n3-97-5 · Moep\nBauplatz 1\nkleines Stahlwerk\nIm Bau\nFertig um 30.12., 10:23 Uhr\n02:35:58\n"
        "Abbruch\n×\nBauplatz 2\nKraftwerk (Solar) (orbital)\nWarteschlange\nFertig um 31.12., 10:23 Uhr\n"
        "1 T 02:35:58\nAbbruch\n×\nSCHIFFSBAU\n"
    )
    first, second = parse_build_status(text)[(3, 97, 5)]
    assert first["remaining_seconds"] == 2 * 3600 + 35 * 60 + 58
    assert (second["name"], second["status"]) == ("Kraftwerk (Solar) (orbital)", "Warteschlange")
    assert second["remaining_seconds"] == 86400 + 2 * 3600 + 35 * 60 + 58
    assert second["finish"] == (31, 12, None, 10, 23)

    page = (
        "BAUPLATZ 01\nIm Bau\nEnergielager\n05:29:08 verbleibend\nFertig um 13:20 Uhr (30.12.2026)\n"
        "BAUPLATZ 02\nWarteschlange\ngrosses Haus\n1 T 03:10:00 verbleibend\nFertig um 10:23 Uhr (31.12.2026)\n"
    )
    _, queued = parse_build_queue(page)
    assert queued["name"] == "grosses Haus" and queued["remaining_seconds"] == 86400 + 3 * 3600 + 600


def test_queued_store_gets_the_planner_id(admin_user, admin_client):
    """A store in the queue of the home page carries the planners' store id (user, 2026-12-30: V1 and V2
    planned a queued Energielager once more because it came without id)."""
    submit(fixture_text("buildings_all_2026-12-09.txt"), admin_user)
    home = (
        "AUSBAUSTATUS\n3-111-9 · Heimatwelt\nBauplatz 1\nTauchsieder MK4\nIm Bau\nFertig um 30.12.2099, 10:27 Uhr\n"
        "01:48:16Abbruch\n×\nBauplatz 2\nEnergielager\nWarteschlange\nFertig um 30.12.2099, 13:27 Uhr\n"
        "04:48:16Abbruch\n×\nSCHIFFSBAU\n"
    )
    submit(home, admin_user)
    snapshot = admin_client.get(reverse("start_planner")).context["snapshot"]
    assert [(q["id"], q["name"]) for q in snapshot["queue"]] == [
        ("tauchsieder_mk4", "Tauchsieder MK4"),
        ("energielager", "Energielager"),
    ]


def test_snapshot_takes_the_tax_from_the_economy_page(admin_user, admin_client):
    """The planners read the tax rate of the planet from the newest economy page (user, 2026-12-30)."""
    submit(fixture_text("buildings_all_2026-12-09.txt"), admin_user)
    response = admin_client.get(reverse("start_planner"))
    assert response.context["snapshot"]["tax"] is None
    assert "noch keine Wirtschaftsseite eingefügt" in response.content.decode()

    economy = fixture_text("economy_overview_2026-12-30.txt").replace("Polarstadt\t5 %", "Homeworld\t12 %")
    assert submit(economy, admin_user).paste.parser_key == "economy_overview"
    response = admin_client.get(reverse("start_planner"))
    tax = response.context["snapshot"]["tax"]
    assert (tax["value"], tax["planet"]) == (12, "Homeworld")
    assert "Steuersatz laut Wirtschaftsseite: 12 %" in response.content.decode()
    assert "Pro Planet" in response.content.decode()


def test_v1_calibrates_satisfaction_at_the_tax_of_the_pasted_page():
    """The satisfaction correction uses the tax worked out from the credits of the pasted page, not the value
    under "Jetzt im Spiel" (user, 2027-01-01: the plan skipped Stadtzentrum while satisfaction fell)."""
    from django.conf import settings

    script = (settings.BASE_DIR / "core/static/iudb/js/start-planner.js").read_text(encoding="utf-8")
    assert "const real = S.satRate + lossAtPaste;" in script
    assert "snapTax = Math.max(0, Math.min(100, rate));" in script


def test_v1_shows_credit_and_satisfaction_balance(admin_client):
    """V1 shows what it computes for satisfaction and credits next to the game's rates (user, 2027-01-01)."""
    from django.conf import settings

    script = (settings.BASE_DIR / "core/static/iudb/js/start-planner.js").read_text(encoding="utf-8")
    assert "function drawBalance(b)" in script and "Zufriedenheitsbilanz" in script and "Creditbilanz" in script
    assert 'id="sp-balance"' in (settings.BASE_DIR / "techtree/templates/techtree/start_planner.html").read_text(
        encoding="utf-8"
    )
