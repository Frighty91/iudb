"""Open geo scans: reserving single planets for a scan, with and without JavaScript."""

import pytest
from django.urls import reverse

from scans.models import Planet, ScanReservation

pytestmark = pytest.mark.django_db


@pytest.fixture
def planet():
    return Planet.objects.create(galaxy=1, system=5, position=1, planet_type="Eisplanet")


def test_list_offers_a_reserve_button(member_client, planet):
    html = member_client.get(reverse("open_scans")).content.decode()
    assert reverse("open_scan_toggle", args=[planet.pk]) in html
    assert "Reservieren" in html


def test_reserve_single_planet_with_htmx(member_client, member, planet):
    response = member_client.post(reverse("open_scan_toggle", args=[planet.pk]), HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    assert ScanReservation.objects.get(planet=planet).user == member
    assert "Erneuern" in response.content.decode()


def test_reserve_single_planet_without_javascript(member_client, member, planet):
    response = member_client.post(reverse("open_scan_toggle", args=[planet.pk]))
    assert response.status_code == 302 and response.url == reverse("open_scans")
    assert ScanReservation.objects.get(planet=planet).user == member


def test_second_click_releases_own_reservation(member_client, planet):
    url = reverse("open_scan_toggle", args=[planet.pk])
    member_client.post(url, HTTP_HX_REQUEST="true")
    member_client.post(url, HTTP_HX_REQUEST="true")
    assert not ScanReservation.objects.filter(planet=planet).exists()


def test_guests_get_no_reserve_button(client, guest, planet):
    client.force_login(guest)
    html = client.get(reverse("open_scans")).content.decode()
    assert reverse("open_scan_toggle", args=[planet.pk]) not in html


def test_open_scans_are_compact_cards_with_folding_column_filters(member_client, planet):
    url = reverse("open_scans")
    body = member_client.get(url).content.decode()
    assert "open-cards has-column-filters" in body and "filters-open" not in body
    assert "data-toggle-filters" in body and 'class="c-actions"' in body
    body = member_client.get(url, {"f_type": "stein"}).content.decode()
    assert "has-column-filters filters-open" in body and "Spaltenfilter (aktiv)" in body


def test_reserving_on_page_two_stays_on_page_two(member_client):
    """User report 2026-12-21: after "Reservieren" on page 2 the list jumped back to page 1."""
    planets = [Planet(galaxy=1, system=system, position=1, planet_type="Eisplanet") for system in range(1, 151)]
    Planet.objects.bulk_create(planets)
    page_two = member_client.get(reverse("open_scans"), {"page": 2}).context["page"]
    target = page_two.object_list[0]
    url = reverse("open_scan_toggle", args=[target.pk])
    html = member_client.get(reverse("open_scans"), {"page": 2}).content.decode()
    assert f"{url}?page=2" in html  # the forms post the current page

    response = member_client.post(f"{url}?page=2", HTTP_HX_REQUEST="true")
    assert response.context["page"].number == 2
    assert ScanReservation.objects.filter(planet=target).exists()

    response = member_client.post(f"{url}?page=2")  # without JavaScript: back to page 2
    assert response.status_code == 302 and response.url.endswith("?page=2")
