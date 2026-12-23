"""Start planner (Planer → Startplaner) behind its own permission."""

import json

import pytest
from django.urls import reverse

from accounts.models import Role
from ingest.parsers.building_info import parse_build_queue
from ingest.parsers.planet_status import parse_status
from ingest.services import submit

from .helpers import fixture_text

pytestmark = pytest.mark.django_db


def test_start_planner_needs_permission(member_client):
    assert member_client.get(reverse("start_planner")).status_code == 403
    html = member_client.get(reverse("planner")).content.decode()
    assert reverse("start_planner") not in html


def test_admin_sees_start_planner(admin_client):
    html = admin_client.get(reverse("planner")).content.decode()
    link = f'<a href="{reverse("start_planner")}">Startplaner</a><a href="{reverse("tech_list")}">Liste</a>'
    assert link in html  # left of "Liste"
    response = admin_client.get(reverse("start_planner"))
    assert response.status_code == 200
    data = response.context["planner_data"]
    assert data["R"][-1]["id"] == "kolonie_felsige_planeten"
    assert 'id="sp-data"' in response.content.decode()
    assert json.loads(json.dumps(data))  # serializable for json_script


def test_role_permission_grants_access(client, member):
    role = Role.objects.create(name="Planer", sort_order=9, can_use_start_planner=True)
    member.roles.add(role)
    client.force_login(member)
    assert client.get(reverse("start_planner")).status_code == 200


def test_permission_row_in_role_admin(admin_client):
    html = admin_client.get(reverse("admin_roles")).content.decode()
    assert "Planer: Startplaner nutzen" in html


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
    assert 'id="syncSnap"' in response.content.decode()
    assert 'id="sp-snapshot"' in response.content.decode()


def test_snapshot_only_from_own_pastes(admin_client, member):
    submit(fixture_text("buildings_all_2026-12-09.txt"), member)
    assert admin_client.get(reverse("start_planner")).context["snapshot"] is None
