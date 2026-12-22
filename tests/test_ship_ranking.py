"""Ship transfers in the transfer ranking and the admin page "Rankingauswertung"."""

import pytest
from django.urls import reverse

from ingest.parsers.base import detect
from ingest.parsers.transport_report import TransportReportParser
from ingest.services import process, submit
from logistics.models import RankingShip, TransferShip
from techtree.merge import merge_items
from techtree.models import Cost, Resource, TechItem

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

SHIP_REPORT = "ship_transfer_report_2026-12-20.txt"
SHIP_NAME = "KIS-01 (Systemkolonieschiff)"


def _ship(name=SHIP_NAME, credits=5000):
    ship = TechItem.objects.create(name=name, slug=name.lower().replace(" ", "-")[:40], kind=TechItem.Kind.SHIP)
    if credits:
        Cost.objects.create(item=ship, resource=Resource.for_name("Credits"), amount=credits)
    return ship


def _rows(client, **params):
    response = client.get(reverse("transfer_ranking"), params)
    assert response.status_code == 200
    return {row["name"]: row for row in response.context["ranking_rows"]}


def test_ship_transfer_report_parser():
    text = fixture_text(SHIP_REPORT)
    assert detect(text).key == "transport_report"
    ships, cargo = TransportReportParser().parse(text).records
    assert ships.data["is_ship_transfer"] and ships.data["ships"] == [{"ship": SHIP_NAME, "count": 1}]
    assert (ships.data["sender"], ships.data["receiver"]) == ("SpielerA", "SpielerB")
    assert cargo.data["cargo"][0]["resource"] == "Bevölkerung"


def test_ship_transfer_stores_ships_and_resolves_later(make_user):
    make_user("SpielerA"), make_user("SpielerB")
    paste = submit(fixture_text(SHIP_REPORT), make_user("SpielerB")).paste
    row = TransferShip.objects.get()
    assert (row.ship_name, row.count, row.ship) == (SHIP_NAME, 1, None)
    ship = _ship()
    process(paste)  # reparse
    row = TransferShip.objects.get()
    assert row.ship == ship


def test_ships_count_in_ranking_only_with_option(member_client, make_user):
    make_user("SpielerA"), make_user("SpielerB")
    ship = _ship(credits=5000)
    RankingShip.objects.create(ship=ship, included=True)
    submit(fixture_text(SHIP_REPORT), make_user("SpielerB"))

    assert "SpielerA" not in _rows(member_client, dir="sent")
    sent = _rows(member_client, dir="sent", ships="1")
    assert sent["SpielerA"]["amount"] == 5000 and sent["SpielerA"]["ships"] == 5000
    assert sent["SpielerA"]["count"] == 1
    received = _rows(member_client, dir="received", ships="1", res="credits")
    assert received["SpielerB"]["amount"] == 5000
    total = _rows(member_client, dir="total", ships="1")
    assert (total["SpielerA"]["ships"], total["SpielerB"]["ships"]) == (5000, -5000)
    # other resources leave ships out
    assert "SpielerA" not in _rows(member_client, dir="sent", ships="1", res="eisen")


def test_unticked_ship_does_not_count(member_client, make_user):
    make_user("SpielerA"), make_user("SpielerB")
    _ship()
    submit(fixture_text(SHIP_REPORT), make_user("SpielerB"))
    assert "SpielerA" not in _rows(member_client, dir="sent", ships="1")


def test_ranking_settings_page(admin_client, member_client, make_user):
    make_user("SpielerA"), make_user("SpielerB")
    ship = _ship(credits=5000)
    submit(fixture_text(SHIP_REPORT), make_user("SpielerB"))

    assert admin_client.get(reverse("admin_placeholder2")).url == reverse("ranking_settings")
    html = admin_client.get(reverse("ranking_settings")).content.decode()
    assert SHIP_NAME in html and f'name="include_{ship.pk}"' in html and "Rankingauswertung" in html

    admin_client.post(reverse("ranking_settings"), {f"include_{ship.pk}": "1", f"credits_{ship.pk}": "7.000"})
    setting = RankingShip.objects.get(ship=ship)
    assert (setting.included, setting.credits) == (True, 7000)
    assert _rows(member_client, dir="sent", ships="1")["SpielerA"]["amount"] == 7000

    # an empty field falls back to the tech tree
    admin_client.post(reverse("ranking_settings"), {f"include_{ship.pk}": "1", f"credits_{ship.pk}": ""})
    assert _rows(member_client, dir="sent", ships="1")["SpielerA"]["amount"] == 5000


def test_ranking_settings_needs_permission(member_client):
    assert member_client.get(reverse("ranking_settings")).status_code == 403


def test_merging_ships_keeps_one_ranking_setting():
    target = _ship()
    source = TechItem.objects.create(name="kis 01", slug="kis-01", kind=TechItem.Kind.SHIP, game_id="kis_01")
    RankingShip.objects.create(ship=target, included=True)
    RankingShip.objects.create(ship=source, included=False)
    merge_items(source, target)
    assert RankingShip.objects.get().ship == target
