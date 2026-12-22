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
    assert phone.data["entries"] == desktop.data["entries"] and not phone.warnings
    assert phone.data["own_tax"] == desktop.data["own_tax"]
    # the phone copy has no "<name> · Profil bearbeiten" line
    assert (desktop.data["owner"], phone.data["owner"]) == ("SpielerAJ", "")


def test_treasury_parser_own_tax_history():
    (record,) = AllianceTreasuryParser().parse(fixture_text(TREASURY)).records
    own = record.data["own_tax"]
    assert len(own) == 12  # 13 periods, one without tax
    assert own[0]["amount"] == "27.084706"
    assert own[0]["booked_at"].strftime("%d.%m.%Y %H:%M") == "21.12.2026 17:05"
    assert own[-1]["booked_at"].strftime("%d.%m.%Y") == "09.12.2026"


@pytest.mark.django_db
def test_treasury_bookings_are_stored_once(make_user):
    member = make_user("SpielerB")
    paste = submit(fixture_text(TREASURY), member).paste
    # 100 bookings plus 10 own tax payments of SpielerAJ older than the transaction history
    assert TreasuryEntry.objects.count() == 110
    deposit = TreasuryEntry.objects.get(kind=TreasuryEntry.Kind.DEPOSIT)
    assert (deposit.actor, deposit.amount, deposit.paste) == (member, Decimal("25000"), paste)
    # reparse and a second paste of the same page add nothing
    process(paste)
    submit(fixture_text(TREASURY), make_user("SpielerC"))
    assert TreasuryEntry.objects.count() == 110


def _own_tax(name):
    return sum(entry.amount for entry in TreasuryEntry.objects.filter(kind="tax", actor_name=name))


@pytest.mark.django_db
def test_own_tax_history_counts_once_for_the_page_owner(make_user):
    # PC copy: the owner comes from the profile line in the sidebar, not from the submitter
    submit(fixture_text(TREASURY), make_user("SpielerB"))
    assert _own_tax("SpielerAJ") == Decimal("120.222896")
    assert TreasuryEntry.objects.filter(actor_name="SpielerAJ", balance__isnull=True).count() == 10


@pytest.mark.django_db
def test_own_tax_history_from_phone_counts_for_the_submitter(make_user):
    owner = make_user("SpielerAJ")
    submit(fixture_text(TREASURY_PHONE), owner)
    assert _own_tax("SpielerAJ") == Decimal("120.222896")
    # the PC copy afterwards adds nothing
    submit(fixture_text(TREASURY), make_user("SpielerB"))
    assert _own_tax("SpielerAJ") == Decimal("120.222896")


@pytest.mark.django_db
def test_own_tax_first_gets_balance_from_transaction_history(make_user):
    owner = make_user("SpielerAJ")
    text = fixture_text(TREASURY_PHONE)
    only_own = text[: text.index("Transaktionshistorie")] + "Transaktionshistorie\n"
    submit(only_own, owner)
    assert TreasuryEntry.objects.count() == 12
    submit(text, owner)
    assert _own_tax("SpielerAJ") == Decimal("120.222896")
    payment = TreasuryEntry.objects.get(actor_name="SpielerAJ", amount=Decimal("27.084706"))
    assert payment.balance == Decimal("62542.222596")
    assert payment.booked_at.strftime("%H:%M") == "17:06"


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


@pytest.mark.django_db
def test_weight_fields_show_saved_values(admin_client):
    """Number inputs need a decimal point: German output ("2,5") would leave them empty."""
    admin_client.post(reverse("transfer_ranking"), {"weight_allianzkasse": "2,5"})
    html = admin_client.get(reverse("transfer_ranking")).content.decode()
    assert 'name="weight_allianzkasse" value="2.5"' in html
