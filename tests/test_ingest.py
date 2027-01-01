import pytest
from django.core.management import call_command
from django.urls import reverse

from ingest.models import Paste
from ingest.services import process, submit
from scans.models import GeoScan, Planet
from tests.helpers import fixture_text

pytestmark = pytest.mark.django_db


def test_submit_geo_report_creates_planet_and_scan(member):
    result = submit(fixture_text("synthetic_geo_report_new.txt"), member)
    assert result.paste.status == Paste.Status.OK
    assert result.paste.parser_key == "geo_report"
    planet = Planet.objects.get(galaxy=2, system=99, position=7)
    assert planet.latest_geoscan.life_conditions == 130
    assert planet.planet_type == "Steinplanet"
    assert planet.latest_geoscan.submitted_by == member
    assert result.counts == {"neu": 1}


def test_same_text_twice_is_not_stored_again(member, admin_user):
    text = fixture_text("synthetic_geo_report_new.txt")
    submit(text, member)
    second = submit(text + "\r\n", admin_user)  # different line endings do not count
    assert second.already_known
    assert Paste.objects.count() == 1
    assert GeoScan.objects.count() == 1


def test_same_report_in_different_text_is_duplicate(member, admin_user):
    submit(fixture_text("synthetic_geo_report_new.txt"), member)
    other = submit("Kopie aus dem Forum:\n" + fixture_text("synthetic_geo_report_new.txt"), admin_user)
    assert other.paste.result[0]["status"] == "duplicate"
    assert GeoScan.objects.count() == 1


def test_newer_scan_becomes_latest_older_does_not(member):
    newer = fixture_text("synthetic_geo_report_new.txt")
    older = newer.replace("08.12.2026 14:32", "01.12.2026 10:00").replace("130%", "157%")
    submit(newer, member)
    result = submit(older, member)
    assert result.paste.result[0]["message"] == "älter als der aktuelle Scan"
    planet = Planet.objects.get(galaxy=2, system=99, position=7)
    assert planet.geoscans.count() == 2
    assert planet.latest_geoscan.life_conditions == 130


def test_unrecognized_text_is_kept_and_reparse_works(member, monkeypatch):
    result = submit(fixture_text("unrecognized.txt"), member)
    assert result.paste.status == Paste.Status.UNRECOGNIZED
    assert Paste.objects.filter(status="unrecognized").count() == 1
    # a later parser recognizes the text: reparse processes it again
    process(result.paste, parser_key="geo_report")
    result.paste.refresh_from_db()
    assert result.paste.parser_key == "geo_report"


def test_reparse_updates_existing_scan(member):
    result = submit(fixture_text("synthetic_geo_report_new.txt"), member)
    scan = GeoScan.objects.get()
    scan.life_conditions = 1
    scan.save()
    call_command("reparse", "--all")
    scan.refresh_from_db()
    assert scan.life_conditions == 130
    result.paste.refresh_from_db()
    assert result.paste.result[0]["status"] == "updated"


def test_deleting_paste_removes_scans(admin_client, member):
    result = submit(fixture_text("synthetic_geo_two_reports.txt"), member)
    assert GeoScan.objects.count() == 2
    response = admin_client.post(reverse("paste_delete", args=[result.paste.pk]))
    assert response.status_code == 302
    assert GeoScan.objects.count() == 0
    assert Planet.objects.get(galaxy=2, system=99, position=1).latest_geoscan is None


def test_paste_view_end_to_end(member_client):
    response = member_client.post(reverse("paste_new"), {"text": fixture_text("synthetic_geo_two_reports.txt")})
    assert response.status_code == 200
    assert "Geoscan 2:99:1" in response.content.decode()
    assert GeoScan.objects.count() == 2


def test_guest_cannot_paste(client, guest):
    client.force_login(guest)
    assert client.get(reverse("paste_new")).status_code == 403
    assert client.post(reverse("paste_new"), {"text": "x"}).status_code == 403


def test_member_sees_only_own_pastes(client, member, admin_user):
    own = submit(fixture_text("synthetic_geo_report_new.txt"), member).paste
    foreign = submit(fixture_text("synthetic_geo_report_inline.txt"), admin_user).paste
    client.force_login(member)
    assert client.get(reverse("paste_detail", args=[own.pk])).status_code == 200
    assert client.get(reverse("paste_detail", args=[foreign.pk])).status_code == 403


def test_pages_bookmarklet_files_each_page(member_client, member):
    import json

    from core.models import SiteSettings

    url = reverse("pages_bookmarklet")
    window = member_client.get(url)
    assert window.status_code == 200 and "iceuniverse.de" in window.content.decode()
    assert window["Cross-Origin-Opener-Policy"] == "unsafe-none"  # the game tab keeps its handle
    pages = [
        {"name": "Gebäude", "text": fixture_text("synthetic_geo_report_new.txt")},
        {"name": "Forschung", "text": ""},
    ]
    got = member_client.post(url, json.dumps({"pages": pages}), content_type="application/json").json()
    assert [r["page"] for r in got["results"]] == ["Gebäude", "Forschung"]
    assert got["results"][1]["title"] == "kein Text"
    assert Paste.objects.filter(submitted_by=member, source="Bookmarklet").count() == 1
    bad = member_client.post(url, "kein json", content_type="application/json")
    assert bad.status_code == 400
    site = SiteSettings.load()
    site.allow_ingest_bookmarklet = False
    site.save()
    assert member_client.get(url).status_code == 400  # switched off by the admin


def test_planner_offers_the_pages_bookmarklet(admin_client):
    page = admin_client.get(reverse("start_planner")).content.decode()
    assert "Planetenübersicht/Gebäude/Forschung/Wirtschaft senden" in page and "javascript:" in page


def test_pages_bookmarklet_also_reads_the_economy_page(admin_client):
    """The economy page is the fourth page (user, 2026-12-30)."""
    from urllib.parse import unquote

    code = unquote(admin_client.get(reverse("start_planner")).context["pages_bookmarklet_href"])
    for menu in ("Planeten ausbauen", "Technologien entwickeln", "Produktion & Verbrauch", "Heimatwelt|Kolonie"):
        assert menu in code


def test_paste_page_offers_both_bookmarklets(member_client):
    page = member_client.get(reverse("paste_new")).content.decode()
    assert "Aktuelle Seite senden" in page and "Planetenübersicht/Gebäude/Forschung/Wirtschaft senden" in page


def test_pages_bookmarklet_handles_the_folded_menu(admin_client):
    """In a narrow window the game folds the menu away; the script opens it (user, 2026-12-30: iPad in phone size)."""
    from urllib.parse import unquote

    code = unquote(admin_client.get(reverse("start_planner")).context["pages_bookmarklet_href"])
    assert "menuToggle" in code and "sidebarHidden" in code


def test_bookmarklets_have_copyable_code_for_phones(admin_client):
    """Firefox on a phone cannot copy the bookmarklet link; the code is offered to copy (user, 2027-01-01)."""
    page = admin_client.get(reverse("paste_new")).content.decode()
    assert 'id="bm-code-page"' in page and 'id="bm-code-pages"' in page and 'data-copy-from="bm-code-pages"' in page
    assert "javascript:" in page.split('id="bm-code-pages"')[1].split("</textarea>")[0]


def test_bookmarklets_offer_a_button_when_the_popup_is_blocked(admin_client):
    """Firefox blocks a bookmarklet's popup; both bookmarklets then show "An iudb senden" (user, 2027-01-01)."""
    from urllib.parse import unquote

    context = admin_client.get(reverse("paste_new")).context
    single, pages = context["bookmarklet_href"], unquote(context["pages_bookmarklet_href"])
    assert "An iudb senden" in single and "about:blank" in single
    assert "%" not in single and "#" not in single
    assert "An iudb senden" in pages
