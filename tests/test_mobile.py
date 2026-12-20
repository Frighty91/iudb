"""Markup the mobile layout relies on (see docs/mobile.md)."""

import re

import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db

TABLE_PAGES = [
    "home",
    "scan_list",
    "player_list",
    "member_list",
    "paste_list",
    "order_list",
    "reservation_list",
    "scan_highscore",
    "universe_statistics",
    "member_planets",
]


def test_base_layout_has_collapsible_navigation(member_client):
    html = member_client.get(reverse("home")).content.decode()
    assert 'class="nav-toggle" aria-controls="mainnav"' in html
    assert 'id="mainnav"' in html
    assert "iudb/js/app.js" in html
    assert 'classList.add("js")' in html


@pytest.mark.parametrize("name", TABLE_PAGES)
def test_tables_scroll_horizontally(member_client, name):
    html = member_client.get(reverse(name)).content.decode()
    tables = re.findall(r"(\S+)\s*<table\b", html)
    assert tables, f"{name} shows no table"
    for before in tables:
        assert before in ('class="overflow-auto">', 'class="table-scroll">'), f"{name}: table without scroll wrapper"


@pytest.mark.parametrize("name", ["scan_list", "player_list", "tech_list"])
def test_filter_panel_is_closed_without_filter_and_open_with_one(member_client, name):
    url = reverse(name)
    assert '<details class="filter-panel">' in member_client.get(url).content.decode()
    html = member_client.get(url, {"q": "x"} if name != "scan_list" else {"galaxy": "3"}).content.decode()
    assert '<details class="filter-panel" open>' in html
    assert "Filter (aktiv)" in html


def test_paste_page_offers_clipboard_button_and_keeps_text_unchanged(member_client):
    html = member_client.get(reverse("paste_new")).content.decode()
    assert 'data-paste-into="id_text"' in html
    for attr in ['autocorrect="off"', 'autocapitalize="off"', 'spellcheck="false"']:
        assert attr in html


@pytest.mark.parametrize(
    ("name", "label"), [("scan_list", "Koordinaten"), ("member_list", "Rang"), ("open_scans", "Planetentyp")]
)
def test_wide_tables_turn_into_cards_on_phones(member_client, name, label):
    html = member_client.get(reverse(name)).content.decode()
    assert re.search(r'<table class="[^"]*\btable-cards\b', html), f"{name}: no card table"
    assert f'data-label="{label}"' in html


CARD_TEMPLATES = [
    "accounts/templates/accounts/admin_parser_history.html",
    "accounts/templates/accounts/audit_log.html",
    "accounts/templates/accounts/invite_list.html",
    "economy/templates/economy/overview.html",
    "ingest/templates/ingest/paste_list.html",
    "logistics/templates/logistics/_transfer_pivot.html",
    "logistics/templates/logistics/offer_detail.html",
    "logistics/templates/logistics/offer_list.html",
    "logistics/templates/logistics/order_detail.html",
    "logistics/templates/logistics/order_list.html",
    "logistics/templates/logistics/ranking.html",
    "logistics/templates/logistics/transfer_list.html",
    "scans/templates/scans/highscore.html",
    "scans/templates/scans/planet_detail.html",
    "sitting/templates/sitting/_table.html",
    "sitting/templates/sitting/history.html",
    "sitting/templates/sitting/mine.html",
    "universe/templates/universe/_player_table.html",
    "universe/templates/universe/alliance_detail.html",
    "universe/templates/universe/alliance_list.html",
    "universe/templates/universe/member_planets.html",
    "universe/templates/universe/player_detail.html",
    "universe/templates/universe/reservation_list.html",
    "universe/templates/universe/statistics.html",
    "universe/templates/universe/system_detail.html",
]


@pytest.mark.parametrize("path", CARD_TEMPLATES)
def test_wide_tables_on_other_pages_are_card_tables(path):
    """Tables with many columns use the card layout; app.js fills in the labels from the header."""
    from django.conf import settings

    source = (settings.BASE_DIR / path).read_text(encoding="utf-8")
    assert re.search(r'<table class="[^"]*\btable-cards\b', source), f"{path}: no card table"


def test_card_labels_come_from_the_header_and_cards_need_javascript(member_client):
    from django.conf import settings

    script = (settings.BASE_DIR / "core/static/iudb/js/app.js").read_text(encoding="utf-8")
    assert "function labelCardTables" in script
    css = (settings.BASE_DIR / "core/static/iudb/css/app.css").read_text(encoding="utf-8")
    assert ".js table.table-cards" in css
    html = member_client.get(reverse("order_list")).content.decode()
    assert 'classList.add("js")' in html
    assert re.search(r'<table class="[^"]*\btable-cards\b', html)


def test_member_list_uses_compact_member_cards(member_client):
    html = member_client.get(reverse("member_list")).content.decode()
    assert re.search(r'<table class="[^"]*\bmember-cards\b', html)
    assert 'class="m-name"' in html and 'data-short="Heimat"' in html
