"""Orders of resources and ships with partial deliveries."""

import pytest
from django.urls import reverse

from accounts.models import AuditEvent
from logistics.models import Delivery, Order, OrderLine
from techtree.models import Resource, TechItem

pytestmark = pytest.mark.django_db


@pytest.fixture
def items():
    return {
        "eisen": Resource.for_name("Eisen"),
        "stahl": Resource.for_name("Stahl"),
        "energie": Resource.for_name("Energie"),
        "ship": TechItem.objects.create(name="Systrans", slug="systrans", kind=TechItem.Kind.SHIP),
    }


@pytest.fixture
def order(member, items):
    order = Order.objects.create(requester=member, galaxy=3, system=42, position=3, purpose="Ausbau Werft")
    OrderLine.objects.create(order=order, resource=items["eisen"], quantity=1000)
    OrderLine.objects.create(order=order, ship=items["ship"], quantity=2)
    return order


def lines(order):
    return {str(line.item): line for line in order.lines.all()}


def deliver(client, order, **quantities):
    data = {f"line_{lines(order)[name].pk}": qty for name, qty in quantities.items()}
    return client.post(reverse("delivery_create", args=[order.pk]), data)


# --- creating orders ----------------------------------------------------------------------------


def test_create_form_lists_transportable_resources_and_ships(member_client, member, items):
    member.home_planet = "3:42:3"
    member.save()
    response = member_client.get(reverse("order_create"))
    content = response.content.decode()
    assert response.status_code == 200
    assert "Eisen" in content and "Systrans" in content
    assert f'name="res_{items["energie"].pk}"' not in content
    assert 'value="3:42:3"' in content


def test_create_order(member_client, member, items):
    response = member_client.post(
        reverse("order_create"),
        {
            "target": "3:42:3",
            "priority": "2",
            "purpose": "Ausbau Werft",
            "note": "",
            f"res_{items['eisen'].pk}": "5000",
            f"res_{items['stahl'].pk}": "",
            f"ship_{items['ship'].pk}": "3",
        },
    )
    order = Order.objects.get()
    assert response.status_code == 302 and response.url == order.get_absolute_url()
    assert (order.requester, order.coords, order.priority) == (member, "3:42:3", Order.Priority.URGENT)
    assert {str(line.item): line.quantity for line in order.lines.all()} == {"Eisen": 5000, "Systrans": 3}
    assert AuditEvent.objects.filter(action="order.created").exists()


def test_create_form_offers_own_planets(member_client, member, items):
    """The target is picked from the member's planets: home planet, planets with a status, planets of system views
    (user, 2027-01-01)."""
    from django.utils import timezone

    from economy.models import PlanetStatus
    from ingest.models import Paste
    from scans.models import Planet
    from universe.models import Occupation, Player

    member.home_planet = "3:42:3"
    member.save()
    PlanetStatus.objects.create(
        user=member,
        paste=Paste.objects.create(raw_text="Planetenstatus", submitted_by=member),
        galaxy=3,
        system=42,
        position=3,
        planet_name="Eisblume",
        seen_at=timezone.now(),
        is_latest=True,
    )
    Occupation.objects.create(
        planet=Planet.objects.create(galaxy=3, system=65, position=2),
        owner=Player.objects.create(name=member.username.upper()),
        planet_name="Polarstadt",
        seen_at=timezone.now(),
    )
    form = member_client.get(reverse("order_create")).context["form"]
    assert form.fields["planet"].choices[:2] == [
        ("3:42:3", "3:42:3 Eisblume (Heimatplanet)"),
        ("3:65:2", "3:65:2 Polarstadt"),
    ]
    assert form.initial["planet"] == "3:42:3"

    response = member_client.post(
        reverse("order_create"), {"planet": "3:65:2", "target": "", "priority": "1", f"res_{items['eisen'].pk}": "100"}
    )
    assert response.status_code == 302 and Order.objects.get().coords == "3:65:2"


def test_create_order_needs_a_planet(member_client, items):
    response = member_client.post(
        reverse("order_create"), {"planet": "", "target": "", "priority": "1", f"res_{items['eisen'].pk}": "100"}
    )
    assert "Bitte einen Planeten wählen" in response.content.decode()
    assert not Order.objects.exists()


def test_create_order_needs_quantity_and_coords(member_client, items):
    response = member_client.post(reverse("order_create"), {"target": "irgendwo", "priority": "1"})
    content = response.content.decode()
    assert response.status_code == 200
    assert "Koordinaten wie 3:42:3" in content and "mindestens eine Menge" in content
    assert not Order.objects.exists()


def test_guest_can_read_but_not_order(client, guest, order):
    client.force_login(guest)
    assert client.get(reverse("order_list")).status_code == 200
    detail = client.get(order.get_absolute_url())
    assert detail.status_code == 200 and "Lieferung eintragen" not in detail.content.decode()
    assert client.get(reverse("order_create")).status_code == 403
    assert deliver(client, order, Eisen=10).status_code == 403


def test_list_filters(member_client, make_user, order, items):
    other = make_user("anderer")
    done = Order.objects.create(requester=other, galaxy=1, system=1, position=1, status=Order.Status.DONE)
    OrderLine.objects.create(order=done, resource=items["stahl"], quantity=5)
    open_page = member_client.get(reverse("order_list")).content.decode()
    assert f"#{order.pk}<" in open_page and f"#{done.pk}<" not in open_page
    done_page = member_client.get(reverse("order_list"), {"status": "done"}).content.decode()
    assert f"#{done.pk}<" in done_page and f"#{order.pk}<" not in done_page
    mine = member_client.get(reverse("order_list"), {"status": "all", "mine": "on"}).content.decode()
    assert f"#{order.pk}<" in mine and f"#{done.pk}<" not in mine


# --- deliveries ---------------------------------------------------------------------------------


def test_partial_and_full_delivery(client, make_user, order):
    supplier = make_user("lieferant")
    client.force_login(supplier)
    deliver(client, order, Eisen=400)
    order.refresh_from_db()
    assert order.status == Order.Status.OPEN
    assert lines(order)["Eisen"].remaining == 600
    deliver(client, order, Eisen=600, Systrans=2)
    order.refresh_from_db()
    assert order.status == Order.Status.DONE and order.closed_by is None and order.closed_at
    assert Delivery.objects.filter(supplier=supplier).count() == 3


def test_delivery_cannot_exceed_open_quantity(member_client, order):
    response = deliver(member_client, order, Eisen=1001)
    assert response.status_code == 302
    assert not Delivery.objects.exists()


def test_delivery_on_closed_order_is_refused(member_client, order):
    Order.objects.filter(pk=order.pk).update(status=Order.Status.CANCELLED)
    deliver(member_client, order, Eisen=10)
    assert not Delivery.objects.exists()


def test_deleting_delivery_reopens_auto_completed_order(client, make_user, member, order):
    supplier = make_user("lieferant")
    client.force_login(supplier)
    deliver(client, order, Eisen=1000, Systrans=2)
    order.refresh_from_db()
    assert order.status == Order.Status.DONE
    delivery = Delivery.objects.filter(line__ship__isnull=False).get()
    client.force_login(member)  # requester, not supplier: may not delete
    client.post(reverse("delivery_delete", args=[delivery.pk]))
    assert Delivery.objects.filter(pk=delivery.pk).exists()
    client.force_login(supplier)
    client.post(reverse("delivery_delete", args=[delivery.pk]))
    order.refresh_from_db()
    assert not Delivery.objects.filter(pk=delivery.pk).exists()
    assert order.status == Order.Status.OPEN and order.closed_at is None


# --- closing ------------------------------------------------------------------------------------


def test_requester_closes_and_reopens(member_client, member, order):
    member_client.post(reverse("order_close", args=[order.pk]))
    order.refresh_from_db()
    assert order.status == Order.Status.DONE and order.closed_by == member
    member_client.post(reverse("order_reopen", args=[order.pk]))
    order.refresh_from_db()
    assert order.status == Order.Status.OPEN and order.closed_by is None


def test_manual_close_survives_delivery_delete(client, make_user, member, order):
    supplier = make_user("lieferant")
    client.force_login(supplier)
    deliver(client, order, Eisen=100)
    client.force_login(member)
    client.post(reverse("order_close", args=[order.pk]))
    client.force_login(supplier)
    client.post(reverse("delivery_delete", args=[Delivery.objects.get().pk]))
    order.refresh_from_db()
    assert order.status == Order.Status.DONE and order.closed_by == member


def test_only_requester_or_manager_may_cancel(client, make_user, admin_user, order):
    client.force_login(make_user("anderer"))
    client.post(reverse("order_cancel", args=[order.pk]))
    order.refresh_from_db()
    assert order.status == Order.Status.OPEN
    client.force_login(admin_user)
    client.post(reverse("order_cancel", args=[order.pk]))
    order.refresh_from_db()
    assert order.status == Order.Status.CANCELLED and order.closed_by == admin_user
    assert AuditEvent.objects.filter(action="order.cancelled").exists()


# --- editing ------------------------------------------------------------------------------------


def edit_data(items, **overrides):
    data = {"target": "3:42:3", "priority": "1", "purpose": "Ausbau Werft", "note": ""}
    data.update({f"res_{items['eisen'].pk}": "1000", f"ship_{items['ship'].pk}": "2"})
    data.update(overrides)
    return data


def test_requester_edits_order(member_client, order, items):
    response = member_client.get(reverse("order_edit", args=[order.pk]))
    assert response.status_code == 200
    assert 'value="1000"' in response.content.decode()
    data = edit_data(
        items,
        target="3:42:4",
        priority="2",
        **{f"res_{items['eisen'].pk}": "1500", f"ship_{items['ship'].pk}": "", f"res_{items['stahl'].pk}": "50"},
    )
    response = member_client.post(reverse("order_edit", args=[order.pk]), data)
    assert response.status_code == 302
    order.refresh_from_db()
    assert order.coords == "3:42:4" and order.priority == 2
    assert {name: line.quantity for name, line in lines(order).items()} == {"Eisen": 1500, "Stahl": 50}
    assert AuditEvent.objects.filter(action="order.edited").exists()


def test_edit_cannot_go_below_delivered(client, make_user, member, order, items):
    client.force_login(make_user("lieferant"))
    deliver(client, order, Eisen=400, Systrans=1)
    client.force_login(member)
    url = reverse("order_edit", args=[order.pk])
    response = client.post(url, edit_data(items, **{f"res_{items['eisen'].pk}": "300"}))
    assert response.status_code == 200 and "Nicht weniger als schon geliefert" in response.content.decode()
    response = client.post(url, edit_data(items, **{f"ship_{items['ship'].pk}": ""}))
    assert response.status_code == 200 and "kann nicht entfernt werden" in response.content.decode()
    assert lines(order)["Eisen"].quantity == 1000 and "Systrans" in lines(order)


def test_lowering_to_delivered_completes_order(client, make_user, member, order, items):
    client.force_login(make_user("lieferant"))
    deliver(client, order, Eisen=400, Systrans=2)
    client.force_login(member)
    client.post(reverse("order_edit", args=[order.pk]), edit_data(items, **{f"res_{items['eisen'].pk}": "400"}))
    order.refresh_from_db()
    assert order.status == Order.Status.DONE and order.closed_by is None


def test_only_requester_or_manager_may_edit_open_orders(client, make_user, order, items):
    client.force_login(make_user("anderer"))
    url = reverse("order_edit", args=[order.pk])
    client.post(url, edit_data(items, priority="2"))
    order.refresh_from_db()
    assert order.priority == 1
    Order.objects.filter(pk=order.pk).update(status=Order.Status.DONE)
    client.force_login(order.requester)
    assert client.get(url).status_code == 302


def test_detail_shows_actions_for_partially_delivered_order(member_client, order):
    content = member_client.get(reverse("order_detail", args=[order.pk])).content.decode()
    assert reverse("order_edit", args=[order.pk]) in content
    assert reverse("order_close", args=[order.pk]) in content


def test_order_line_needs_resource_or_ship(order, items):
    from django.db import IntegrityError, transaction

    with pytest.raises(IntegrityError), transaction.atomic():
        OrderLine.objects.create(order=order, quantity=5)
    with pytest.raises(IntegrityError), transaction.atomic():
        OrderLine.objects.create(order=order, resource=items["eisen"], ship=items["ship"], quantity=5)


# --- bookmarklet "aktuelle Bestellung ausfüllen" ------------------------------------------------


def test_fleet_order_and_visibility_helpers(order):
    import json

    from logistics.fleet import fleet_order, in_visibility

    data = json.loads(fleet_order(order))
    assert data["order"] == order.pk and data["target"] == [3, 42, 3]
    assert data["missions"] == {"resources": "Transportieren", "ships": "Übergeben"}
    assert in_visibility("3:30 bis 3:50", 3, 42) is True
    assert in_visibility("3:84 bis 3:110, 4:1 bis 4:12", 3, 42) is False
    assert in_visibility("3:84 bis 3:110, 4:1 bis 4:12", 4, 5) is True
    assert in_visibility("", 3, 42) is None


def test_delivery_in_three_steps_on_the_order_page(member_client, order):
    body = member_client.get(order.get_absolute_url()).content.decode()
    assert "data-delivery-steps=" in body and "Mengen festlegen" in body
    assert 'data-copy-delivery="resources"' in body and 'data-copy-delivery="ships"' in body
    assert 'data-fleet-name="Eisen"' in body and 'data-fleet-kind="ships"' in body
    assert reverse("fleet_bookmarklet") in body
    order.status = Order.Status.DONE
    order.save()
    body = member_client.get(order.get_absolute_url()).content.decode()
    assert "data-delivery-steps=" not in body and "für Flotte kopieren" not in body


def test_order_page_warns_when_target_is_out_of_range(member_client, member, order):
    member.auto_visibility = False
    member.visibility_range = "3:84 bis 3:110"
    member.save()
    body = member_client.get(order.get_absolute_url()).content.decode()
    assert "Nicht in deiner Sichtweite" in body
    member.visibility_range = "3:30 bis 3:50"
    member.save()
    assert "Nicht in deiner Sichtweite" not in member_client.get(order.get_absolute_url()).content.decode()


def test_bookmarklet_page_offers_a_javascript_link(member_client):
    body = member_client.get(reverse("fleet_bookmarklet")).content.decode()
    assert 'href="javascript:' in body
    assert "verschickt nie eine Flotte" in body
    # the script must never press a send button of the game
    from logistics.fleet import BOOKMARKLET_SOURCE

    source = BOOKMARKLET_SOURCE.read_text(encoding="utf-8")
    assert "submit(" not in source and "requestSubmit" not in source
    assert "Flottenauswahl" in source  # only the "open selection" button may be clicked


def test_guest_gets_no_fleet_copy_button(client, guest, order):
    client.force_login(guest)
    body = client.get(order.get_absolute_url()).content.decode()
    assert "für Flotte kopieren" not in body and "data-delivery-steps" not in body


# --- offers: own planets (user, 2027-01-01) --------------------------------------------------------------


def test_offer_start_and_claim_target_from_own_planets(admin_client, admin_user, items):
    from logistics.models import Offer, OfferClaim

    admin_user.home_planet = "3:97:5"
    admin_user.save()
    form = admin_client.get(reverse("offer_create")).context["form"]
    assert form.fields["origin_planet"].choices[0] == ("3:97:5", "3:97:5 (Heimatplanet)")
    assert form.initial["origin_planet"] == "3:97:5"

    response = admin_client.post(
        reverse("offer_create"),
        {"origin_planet": "3:97:5", "origin": "", "note": "", f"res_{items['eisen'].pk}": "500"},
    )
    offer = Offer.objects.get()
    assert response.status_code == 302 and offer.origin == "3:97:5"

    line = offer.lines.get()
    detail = admin_client.get(reverse("offer_detail", args=[offer.pk])).context["claim_form"]
    assert detail.initial["target_planet"] == "3:97:5"
    admin_client.post(
        reverse("offer_claim_create", args=[offer.pk]),
        {"recipient_name": admin_user.username, "target_planet": "3:97:5", "target": "", f"line_{line.pk}": "200"},
    )
    assert OfferClaim.objects.get().target == "3:97:5"

    # other coordinates win over the selection
    admin_client.post(
        reverse("offer_claim_create", args=[offer.pk]),
        {"recipient_name": "SpielerA", "target_planet": "3:97:5", "target": "3:1:1", f"line_{line.pk}": "100"},
    )
    assert OfferClaim.objects.filter(target="3:1:1").count() == 1
