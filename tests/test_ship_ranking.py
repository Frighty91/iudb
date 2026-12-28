"""Ship transfers in the transfer ranking and the admin page "Rankingauswertung"."""

import re

import pytest
from django.urls import reverse

from ingest.parsers.base import detect
from ingest.parsers.transport_report import ShipTransferReportParser, TransportReportParser
from ingest.services import process, submit
from logistics.models import RankingShip, TransferShip
from techtree.merge import merge_items
from techtree.models import Cost, Resource, TechItem

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

SHIP_REPORT = "ship_transfer_report_2026-12-20.txt"
SHIP_NAME = "KIS-01 (Systemkolonieschiff)"


def _ship(name=SHIP_NAME, credits=5000, **costs):
    ship = TechItem.objects.create(name=name, slug=name.lower().replace(" ", "-")[:40], kind=TechItem.Kind.SHIP)
    for resource, amount in {"Credits": credits, **costs}.items():
        if amount:
            Cost.objects.create(item=ship, resource=Resource.for_name(resource), amount=amount)
    return ship


def _rows(client, **params):
    response = client.get(reverse("transfer_ranking"), params)
    assert response.status_code == 200
    return {row["name"]: row for row in response.context["ranking_rows"]}


def test_ship_transfer_report_parser():
    text = fixture_text(SHIP_REPORT)
    assert detect(text).key == "uebergabe_report"
    assert TransportReportParser().recognize(text) == 0  # "Transportbericht" only
    ships, cargo = ShipTransferReportParser().parse(text).records
    assert ships.data["is_ship_transfer"] and ships.data["ships"] == [{"ship": SHIP_NAME, "count": 1}]
    assert (ships.data["sender"], ships.data["receiver"]) == ("SpielerA", "SpielerB")
    assert cargo.data["cargo"][0]["resource"] == "Bevölkerung"


def test_ship_transfer_stores_ships_and_resolves_later(make_user):
    make_user("SpielerA"), make_user("SpielerB")
    paste = submit(fixture_text(SHIP_REPORT), make_user("SpielerB")).paste
    assert paste.parser_key == "uebergabe_report"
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
    # tooltip of "davon Schiffe": ship types with count, received ones negative in the total
    assert total["SpielerA"]["ship_tip"] == f"{SHIP_NAME}: +1"
    assert total["SpielerB"]["ship_tip"] == f"{SHIP_NAME}: −1"
    assert sent["SpielerA"]["ship_tip"] == f"{SHIP_NAME}: 1"
    html = member_client.get(reverse("transfer_ranking"), {"dir": "total", "ships": "1"}).content.decode()
    assert f'class="tip" tabindex="0" role="note" aria-label="{SHIP_NAME}: +1"' in html
    # crowns for the first places: gold and silver here, no bronze with two players
    assert 'aria-label="Platz 1 (Gold)"' in html and 'aria-label="Platz 2 (Silber)"' in html
    assert "Platz 3 (Bronze)" not in html
    # a resource the ship does not cost leaves it out
    assert "SpielerA" not in _rows(member_client, dir="sent", ships="1", res="eisen")


def test_ships_count_with_all_resources_and_weights(admin_client, member_client, make_user):
    make_user("SpielerA"), make_user("SpielerB")
    ship = _ship(credits=5000, Eisen=2000, Stahl=1000)
    RankingShip.objects.create(ship=ship, included=True)
    submit(fixture_text(SHIP_REPORT), make_user("SpielerB"))
    admin_client.post(reverse("transfer_ranking"), {"weight_eisen": "1", "weight_stahl": "2", "weight_credits": "0,5"})

    row = _rows(member_client, dir="sent", ships="1")["SpielerA"]
    assert row["amount"] == 8000 and row["ships"] == 8000
    assert row["score"] == pytest.approx(2000 * 1 + 1000 * 2 + 5000 * 0.5)
    assert _rows(member_client, dir="sent", ships="1", res="eisen")["SpielerA"]["amount"] == 2000
    assert _rows(member_client, dir="sent", ships="1", res="stahl")["SpielerA"]["amount"] == 1000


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
    for key in ("eisen", "stahl", "vv4a", "chemie", "eis", "wasser", "energie", "credits"):
        assert f'name="cost_{ship.pk}_{key}"' in html
    assert 'placeholder="5000"' in html  # tech-tree credits

    url = reverse("ranking_settings")
    admin_client.post(
        url, {f"include_{ship.pk}": "1", f"cost_{ship.pk}_credits": "7.000", f"cost_{ship.pk}_eisen": "300"}
    )
    setting = RankingShip.objects.get(ship=ship)
    assert (setting.included, setting.costs) == (True, {"eisen": 300, "credits": 7000})
    assert _rows(member_client, dir="sent", ships="1", res="credits")["SpielerA"]["amount"] == 7000
    assert _rows(member_client, dir="sent", ships="1", res="eisen")["SpielerA"]["amount"] == 300

    # empty fields fall back to the tech tree, 0 leaves a resource out
    admin_client.post(url, {f"include_{ship.pk}": "1", f"cost_{ship.pk}_eisen": "0"})
    assert _rows(member_client, dir="sent", ships="1", res="credits")["SpielerA"]["amount"] == 5000
    assert "SpielerA" not in _rows(member_client, dir="sent", ships="1", res="eisen")

    # "Standard" resets to the tech-tree costs and ignores the fields
    html = admin_client.get(url).content.decode()
    standard_box = re.compile(rf'name="standard_{ship.pk}"[^>]*>')
    assert "checked" not in standard_box.search(html).group(0)
    admin_client.post(url, {f"include_{ship.pk}": "1", f"standard_{ship.pk}": "1", f"cost_{ship.pk}_eisen": "9"})
    assert RankingShip.objects.get(ship=ship).costs == {}
    html = admin_client.get(url).content.decode()
    assert "checked" in standard_box.search(html).group(0)
    assert f'data-cost-of="{ship.pk}" data-known="5000" value="" disabled' in html


def test_ranking_settings_needs_permission(member_client):
    assert member_client.get(reverse("ranking_settings")).status_code == 403


def test_merging_ships_keeps_one_ranking_setting():
    target = _ship()
    source = TechItem.objects.create(name="kis 01", slug="kis-01", kind=TechItem.Kind.SHIP, game_id="kis_01")
    RankingShip.objects.create(ship=target, included=True)
    RankingShip.objects.create(ship=source, included=False)
    merge_items(source, target)
    assert RankingShip.objects.get().ship == target


# --- ship detail page from the shipyard --------------------------------------------------------


@pytest.mark.parametrize(
    "fixture, name, costs",
    [
        (
            "ship_info_kis01_2026-12-22.txt",
            SHIP_NAME,
            {
                "Eisen": 30000,
                "Stahl": 15000,
                "Chemie": 15000,
                "Eis": 1000,
                "Wasser": 1000,
                "Energie": 25000,
                "Credits": 5000,
            },
        ),
        (
            "ship_info_systrans_2026-12-22.txt",
            "Systrans (Systemtransporter Klasse 1)",
            {"Stahl": 1000, "Chemie": 500, "Energie": 500},
        ),
        (
            "ship_info_lurch_2026-12-22.txt",
            "Lurch (Systemtransporter Klasse 2)",
            {"Stahl": 1250, "Chemie": 300, "Eis": 50, "Wasser": 50, "Energie": 800, "Credits": 75},
        ),
    ],
)
def test_ship_info_parser(fixture, name, costs):
    text = fixture_text(fixture)
    assert detect(text).key == "ship_info"
    (record,) = detect(text).parse(text).records
    data = record.data
    assert (data["kind"], data["name"], data["costs"]) == ("ship", name, costs)
    assert data["requires"] == [] and data["requires_known"] is False
    assert "Besatzung" not in data["costs"] and data["attributes"]["crew"] in (15, 50)
    assert "Übergebbar" in data["attributes"]["actions"]


def test_ship_info_fills_costs_for_the_ranking(admin_client, member_client, make_user):
    make_user("SpielerA"), make_user("SpielerB")
    submit(fixture_text("ship_info_kis01_2026-12-22.txt"), make_user("SpielerB"))
    ship = TechItem.objects.get(kind=TechItem.Kind.SHIP)
    assert ship.name == SHIP_NAME and ship.duration == "2 Tage 00:00:00"
    assert {cost.resource.key: cost.amount for cost in ship.costs.select_related("resource")}["eisen"] == 30000

    html = admin_client.get(reverse("ranking_settings")).content.decode()
    assert 'placeholder="30000"' in html and 'placeholder="5000"' in html
    admin_client.post(reverse("ranking_settings"), {f"include_{ship.pk}": "1"})
    submit(fixture_text(SHIP_REPORT), make_user("SpielerB"))
    assert _rows(member_client, dir="sent", ships="1", res="eisen")["SpielerA"]["amount"] == 30000
