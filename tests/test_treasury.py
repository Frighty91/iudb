"""Alliance treasury ("Allianzkasse"): parser, storage and the transfer ranking."""

from decimal import Decimal

import pytest
from django.urls import reverse

from ingest.parsers.alliance_treasury import AllianceTreasuryParser, parse_credits
from ingest.parsers.base import detect
from ingest.services import process, submit
from logistics.models import TreasuryEntry

from .helpers import fixture_text

TREASURY = "alliance_treasury_2026-12-22.txt"
TREASURY_PHONE = "alliance_treasury_handy_2026-12-22.txt"


def test_parse_credits():
    assert parse_credits("61.386,84444") == Decimal("61386.84444")
    assert parse_credits("10.000") == Decimal("10000")
    assert parse_credits("0,15") == Decimal("0.15")


def test_treasury_parser():
    text = fixture_text(TREASURY)
    assert detect(text).key == "alliance_treasury"
    (record,) = AllianceTreasuryParser().parse(text).records
    data = record.data
    assert data["balance"] == "61386.84444"
    entries = data["entries"]
    assert len(entries) == 100 and not record.warnings
    assert [entry["kind"] for entry in entries].count("payout") == 4
    first = entries[0]
    assert (first["kind"], first["actor"], first["amount"], first["balance"]) == (
        "tax",
        "SpielerA",
        "3.807261",
        "61386.84444",
    )
    assert first["booked_at"].strftime("%d.%m.%Y %H:%M") == "22.12.2026 09:52"
    payout, deposit = entries[1], entries[3]
    assert (payout["kind"], payout["actor"], payout["recipient"], payout["amount"]) == (
        "payout",
        "SpielerB",
        "SpielerC",
        "10000",
    )
    assert (deposit["kind"], deposit["actor"], deposit["recipient"], deposit["amount"]) == (
        "deposit",
        "SpielerB",
        "",
        "25000",
    )


def test_treasury_parser_phone_layout():
    """The phone copy has another sidebar but the same bookings as the PC copy."""
    text = fixture_text(TREASURY_PHONE)
    assert detect(text).key == "alliance_treasury"
    (phone,) = AllianceTreasuryParser().parse(text).records
    (desktop,) = AllianceTreasuryParser().parse(fixture_text(TREASURY)).records
    assert phone.data == desktop.data and not phone.warnings


@pytest.mark.django_db
def test_treasury_bookings_are_stored_once(make_user):
    member = make_user("SpielerB")
    paste = submit(fixture_text(TREASURY), member).paste
    assert TreasuryEntry.objects.count() == 100
    deposit = TreasuryEntry.objects.get(kind=TreasuryEntry.Kind.DEPOSIT)
    assert (deposit.actor, deposit.amount, deposit.paste) == (member, Decimal("25000"), paste)
    # reparse and a second paste of the same page add nothing
    process(paste)
    submit(fixture_text(TREASURY), make_user("SpielerC"))
    assert TreasuryEntry.objects.count() == 100


def _rows(client, **params):
    response = client.get(reverse("transfer_ranking"), params)
    assert response.status_code == 200
    return {row["name"]: row for row in response.context["ranking_rows"]}


@pytest.mark.django_db
def test_treasury_counts_in_transfer_ranking(member_client, make_user):
    make_user("SpielerB"), make_user("SpielerC")
    submit(fixture_text(TREASURY), make_user("SpielerA"))

    sent = _rows(member_client, dir="sent", res="credits")
    assert sent["SpielerB"]["amount"] == pytest.approx(26530.984624)  # deposit + tax
    assert sent["SpielerB"]["count"] == 0  # bookings are not transfers

    received = _rows(member_client, dir="received", res="credits")
    assert received["SpielerC"]["amount"] == pytest.approx(10000)
    assert "SpielerB" not in received

    total = _rows(member_client, dir="total")
    assert total["SpielerC"]["treasury"] == pytest.approx(12.899766 - 10000)
    assert total["SpielerQ"]["treasury"] == pytest.approx(76.990434 - 3231.031384)

    # other resources leave the treasury out
    assert not _rows(member_client, dir="total", res="eisen")


@pytest.mark.django_db
def test_treasury_weight_is_adjustable(admin_client, make_user):
    submit(fixture_text(TREASURY), make_user("SpielerB"))
    response = admin_client.get(reverse("transfer_ranking"))
    assert 'name="weight_allianzkasse"' in response.content.decode()
    admin_client.post(reverse("transfer_ranking"), {"weight_allianzkasse": "0,5"})
    rows = _rows(admin_client, dir="sent")
    assert rows["SpielerB"]["score"] == pytest.approx(26530.984624 * 0.5)
    assert rows["SpielerB"]["amount"] == pytest.approx(26530.984624)
