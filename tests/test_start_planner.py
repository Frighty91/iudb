"""Start planner (Planer → Startplaner) behind its own permission."""

import json

import pytest
from django.urls import reverse

from accounts.models import Role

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
