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


def test_members_need_to_be_let_in_for_a_new_round(admin_client, admin_user, member):
    from django.test import Client

    _run(admin_client, action="new", name="Alpha 3")
    client = Client()
    client.force_login(member)
    response = client.get(reverse("scan_list"))
    assert response.status_code == 302 and response["Location"] == reverse("round_waiting")
    assert "freigeschaltet" in client.get(reverse("round_waiting")).content.decode()
    # the admin lets the member in
    page = admin_client.get(reverse("rounds_admin")).content.decode()
    assert "Freischaltung für Runde 2" in page
    admin_client.post(reverse("rounds_admin"), {"action": "access", "users": [member.pk]})
    assert client.get(reverse("scan_list")).status_code == 200
    # back in round 1 (no approval needed there) everyone gets in, and in round 2 the approval is kept
    _run(admin_client, action="activate", round=Round.objects.get(number=1).pk)
    assert client.get(reverse("scan_list")).status_code == 200
    _run(admin_client, action="activate", round=Round.objects.get(number=2).pk)
    assert client.get(reverse("scan_list")).status_code == 200


def test_approval_can_be_switched_on_in_the_current_round(admin_client, member):
    from django.test import Client

    client = Client()
    client.force_login(member)
    page = admin_client.get(reverse("rounds_admin")).content.decode()
    assert "Freischaltung für Runde 1" in page and "Einschalten" in page
    # switching on lets in everyone who is there already
    admin_client.post(reverse("rounds_admin"), {"action": "approval", "on": "1"})
    assert Round.active().approval_required and client.get(reverse("scan_list")).status_code == 200
    admin_client.post(reverse("rounds_admin"), {"action": "access"})  # nobody ticked
    assert client.get(reverse("scan_list")).status_code == 302
    admin_client.post(reverse("rounds_admin"), {"action": "approval"})  # off again
    assert client.get(reverse("scan_list")).status_code == 200


def test_settings_belong_to_the_round(admin_client, admin_user, member):
    from accounts.models import Role
    from core.models import SiteSettings
    from war.models import WarSettings

    guest = Role.objects.filter(is_admin=False).order_by("sort_order", "pk").first()
    other = Role.objects.filter(is_admin=False).exclude(pk=guest.pk).first()
    other.can_ingest = True
    other.save()
    member.roles.set([other])
    member.gravity_min, member.gravity_max, member.game_rank = 0.8, 1.6, "HC"
    member.save()
    SiteSettings.objects.update(max_orders_per_user=9, alliance_tag="EK")
    war = WarSettings.load()
    war.spy_green_hours = 3
    war.save()

    _run(admin_client, action="new", name="Alpha 3")
    member.refresh_from_db()
    other.refresh_from_db()
    assert list(member.roles.all()) == [guest] and not other.can_ingest
    assert (member.gravity_min, member.gravity_max, member.game_rank) == (0.5, 2.0, "")
    site = SiteSettings.load()
    assert site.max_orders_per_user == 5 and site.alliance_tag == "EK"
    assert (WarSettings.load().spy_green_hours, WarSettings.load().spy_yellow_hours) == (24, 48)
    assert admin_user.is_alliance_admin

    _run(admin_client, action="activate", round=Round.objects.get(number=1).pk)
    member.refresh_from_db()
    other.refresh_from_db()
    assert list(member.roles.all()) == [other] and other.can_ingest
    assert (member.gravity_min, member.game_rank) == (0.8, "HC")
    assert SiteSettings.load().max_orders_per_user == 9 and WarSettings.load().spy_green_hours == 3
