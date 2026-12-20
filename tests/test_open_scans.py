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
