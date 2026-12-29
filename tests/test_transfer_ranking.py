"""Transfer ranking: transports a player sends to themselves do not count."""

import pytest
from django.urls import reverse
from django.utils import timezone

from logistics.models import Transfer, TransferItem
from techtree.models import Resource

pytestmark = pytest.mark.django_db


def _transfer(sender, receiver, amount, start="1:1:1", target="1:1:2", sender_user=None, receiver_user=None):
    t = Transfer.objects.create(
        sent_at=timezone.now(),
        sender_name=sender,
        receiver_name=receiver,
        sender=sender_user,
        receiver=receiver_user,
        start=start,
        target=target,
    )
    TransferItem.objects.create(transfer=t, resource=Resource.for_name("Eisen"), delivered=amount)
    return t


def _rows(client, **params):
    response = client.get(reverse("transfer_ranking"), params)
    assert response.status_code == 200
    return {row["name"]: row for row in response.context["ranking_rows"]}


def test_self_transfers_do_not_count(member_client, make_user):
    a, b = make_user("SpielerA"), make_user("SpielerB")
    _transfer("SpielerA", "SpielerB", 1000, sender_user=a, receiver_user=b)
    # own planet to own planet: by name (any case) and by account
    _transfer("SpielerA", "spielera", 5000, target="1:1:3")
    _transfer("SpielerB", "SpielerB", 7000, target="1:1:4", sender_user=b, receiver_user=b)

    sent = _rows(member_client, dir="sent", res="eisen")
    assert sent["SpielerA"]["amount"] == 1000 and sent["SpielerA"]["count"] == 1
    assert "SpielerB" not in sent

    received = _rows(member_client, dir="received", res="eisen")
    assert received["SpielerB"]["amount"] == 1000
    assert "SpielerA" not in received

    total = _rows(member_client, dir="total")
    assert total["SpielerA"]["amount"] == 1000 and total["SpielerB"]["amount"] == -1000
