import json

import pytest
from django.urls import reverse

from core.models import Round, RoundArchive
from ingest.models import Paste
from ingest.services import submit
from scans.models import GeoScan, Planet
from techtree.models import OwnedTech, PlannerState, TechItem
from tests.helpers import fixture_text

pytestmark = pytest.mark.django_db

GEO = "geo_report_gold_2026-12-08.txt"


def _run(client, **data):
    """Both steps of the admin page: preview, then code and tick."""
    url = reverse("rounds_admin")
    preview = client.post(url, data)
    assert preview.status_code == 200 and "Kennzahl" in preview.content.decode()
    return client.post(url, {**data, "step": "run", "code": "0815", "understood": "1"})


def test_rounds_page_only_for_admins(member_client, admin_client):
    assert member_client.get(reverse("rounds_admin")).status_code == 403
    page = admin_client.get(reverse("rounds_admin")).content.decode()
    assert "Rundenwechsel" in page and "Runde 1" in page


def test_wrong_code_changes_nothing(admin_client, admin_user):
    submit(fixture_text(GEO), admin_user)
    response = admin_client.post(
        reverse("rounds_admin"), {"action": "new", "name": "Alpha 3", "step": "run", "code": "1234", "understood": "1"}
    )
    assert "Kennzahl falsch" in response.content.decode()
    assert Planet.objects.exists() and Round.active().number == 1 and not RoundArchive.objects.exists()


def test_new_round_and_back_and_forth(admin_client, admin_user):
    submit(fixture_text(GEO), admin_user)
    planets = sorted(Planet.objects.values_list("pk", flat=True))
    scans = GeoScan.objects.count()
    item = TechItem.objects.create(name="Bautechnik", slug="bautechnik", kind=TechItem.Kind.RESEARCH)
    OwnedTech.objects.create(user=admin_user, item=item)
    PlannerState.objects.create(
        user=admin_user,
        player=admin_user,
        data={"iudb-startplaner-v3": json.dumps({"labs": "30"}), "iudb-startplaner-erledigt": "{}"},
    )

    _run(admin_client, action="new", name="Alpha 3")
    assert Round.active().number == 2 and Round.active().name == "Alpha 3"
    assert not Planet.objects.exists() and not GeoScan.objects.exists() and not OwnedTech.objects.exists()
    # the tech tree, accounts and pasted texts stay; the planner keeps its settings, not its ticks
    assert TechItem.objects.filter(pk=item.pk).exists() and Paste.objects.count() == 1
    assert PlannerState.objects.get().data == {"iudb-startplaner-v3": json.dumps({"labs": "30"})}
    assert RoundArchive.objects.filter(round__number=1).count() == 1

    # the same text again belongs to the new round
    submit(fixture_text(GEO), admin_user)
    assert Paste.objects.filter(round=2).count() == 1 and Planet.objects.exists()

    first = Round.objects.get(number=1)
    _run(admin_client, action="activate", round=first.pk)
    assert Round.active().number == 1
    assert sorted(Planet.objects.values_list("pk", flat=True)) == planets and GeoScan.objects.count() == scans
    assert OwnedTech.objects.filter(user=admin_user, item=item).exists()
    assert "iudb-startplaner-erledigt" in PlannerState.objects.get().data

    second = Round.objects.get(number=2)
    _run(admin_client, action="activate", round=second.pk)
    assert Round.active().number == 2 and Planet.objects.exists() and not OwnedTech.objects.exists()
    assert RoundArchive.objects.count() == 3
