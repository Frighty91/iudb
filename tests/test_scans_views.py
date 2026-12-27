from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from core.models import SiteSettings
from ingest.models import Paste
from ingest.services import submit
from scans.models import FilterPreset, Planet
from scans.rating import rate, score_expression, score_info
from tests.helpers import fixture_text

pytestmark = pytest.mark.django_db


@pytest.fixture
def scans(member):
    submit(fixture_text("synthetic_geo_report_new.txt"), member)
    submit(fixture_text("synthetic_geo_two_reports.txt"), member)
    submit(fixture_text("synthetic_geo_report_inline.txt"), member)


def test_rating_tiers_follow_score(scans):
    site = SiteSettings.load()
    assert (site.rating_very_good_points, site.rating_medium_points) == (250, 150)
    ratings = {p.coords: rate(p.latest_geoscan, site)[0] for p in Planet.objects.all()}
    # scores: 2:99:7 258.5, 2:100:3 262.5, 2:99:1 210.5; 2:101:4 is an ice planet without life
    assert ratings == {"2:99:7": "very-good", "2:100:3": "very-good", "2:99:1": "medium", "2:101:4": "ice"}
    site.rating_very_good_points = 260
    site.rating_medium_points = 220
    site.save()
    ratings = {p.coords: rate(p.latest_geoscan)[0] for p in Planet.objects.all()}
    assert ratings == {"2:99:7": "medium", "2:100:3": "very-good", "2:99:1": "weak", "2:101:4": "ice"}


def test_scan_list_filters_and_sorting(member_client, scans):
    response = member_client.get(reverse("scan_list"), {"min_life": 110, "sort": "life"})
    body = response.content.decode()
    assert response.status_code == 200
    assert body.index("2:99:7") < body.index("2:100:3")
    assert "2:99:1" not in body
    response = member_client.get(reverse("scan_list"), {"moon": "1"})
    assert "2:99:1" in response.content.decode()
    assert "2:99:7" not in response.content.decode()


def test_htmx_returns_partial(member_client, scans):
    response = member_client.get(reverse("scan_list"), HTTP_HX_REQUEST="true")
    assert "<html" not in response.content.decode()
    assert "2:99:7" in response.content.decode()


def test_planet_detail_and_csv(member_client, scans):
    response = member_client.get(reverse("planet_detail", args=[2, 99, 7]))
    assert response.status_code == 200
    csv = member_client.get(reverse("scan_csv")).content.decode("utf-8-sig")
    assert csv.splitlines()[0].startswith("Koordinaten;Planetentyp")
    assert "2:99:7;Steinplanet;130;sehr gut;258,5;500000;94;112;40;0,89;nein" in csv


def test_filter_by_special_property(member_client, member):
    submit(fixture_text("geo_report_gold_2026-12-08.txt"), member)
    submit(fixture_text("geo_report_spring_2026-12-08.txt"), member)
    body = member_client.get(reverse("scan_list"), {"special": "gold"}).content.decode()
    assert "3:42:5" in body and "3:42:10" not in body


def test_filter_by_several_ticked_properties(member_client, member):
    submit(fixture_text("geo_report_gold_2026-12-08.txt"), member)
    submit(fixture_text("geo_report_spring_2026-12-08.txt"), member)
    url = reverse("scan_list")
    both = member_client.get(url, {"special": ["Natürliche Quelle", "Wenig Rohstoffe"]}).content.decode()
    assert "3:42:10" in both and "3:42:5" not in both
    none = member_client.get(url, {"special": ["Gold", "Wenig Rohstoffe"]}).content.decode()
    assert "3:42:10" not in none and "3:42:5" not in none
    # the list to tick offers the properties found, and each shows what it does on hover
    page = member_client.get(url, {"alle": "1"}).content.decode()
    assert 'data-special="Natürliche Quelle" checked' in page and 'data-special="Wenig Rohstoffe" checked' in page
    assert "Negative Eigenschaften" in page and "Nebel" in page and "Anderes" in page
    assert 'data-hint="Eine natürliche Quelle stellt Wasser bereit. Sie kann versiegen."' in page
    # unticking works: the filters ask the list address without the current query
    ticked = member_client.get(url, {"special": ["Gold"]}).content.decode()
    assert f'hx-get="{url}"' in ticked
    assert "Alle anhaken</button>" in page  # always there, greyed out while nothing is unticked
    # everything ticked; an unticked property hides its planets
    hidden = member_client.get(url, {"ohne": ["Wenig Rohstoffe"]}).content.decode()
    assert "3:42:5" in hidden and "3:42:10" not in hidden
    assert 'data-special="Wenig Rohstoffe" >' in hidden or 'data-special="Wenig Rohstoffe" hx-get' in hidden
    assert "1 ausgeblendet" in hidden
    # "Nur mit Haken": only planets with a ticked property (here only Gold is ticked)
    others = [n for n in ("Natürliche Quelle", "Wenig Rohstoffe", "Toxisch", "Radioaktiv", "Ureinwohner")]
    only = member_client.get(url, {"nur": "1", "ohne": others}).content.decode()
    assert "3:42:5" in only and "3:42:10" not in only
    assert "Alle aus</button>" in only and "Nur mit Haken" in only
    # an unticked property still hides its planets, even when another property is ticked
    both = member_client.get(url, {"nur": "1", "ohne": ["Wenig Rohstoffe"]}).content.decode()
    assert "3:42:5" in both and "3:42:10" not in both


@pytest.fixture
def real_scans(member):
    for name in ("geo_report_2026-12-09.txt", "geo_report_gold_2026-12-08.txt", "geo_report_spring_2026-12-08.txt"):
        submit(fixture_text(name), member)


def test_score_breakdown_real_reports(real_scans):
    site = SiteSettings.load()
    gold = score_info(Planet.objects.get(system=42, position=5).latest_geoscan, site)
    # 75 + 127 + 101 / 2 + 39 / 4 + Gold 30
    assert gold.value == pytest.approx(292.25)
    assert ("Gold", 30.0) in gold.parts
    spring = score_info(Planet.objects.get(system=42, position=10).latest_geoscan, site)
    # 64.4 + 72.8 + 45.5 / 2 + 110 / 4 + Natürliche Quelle 5 + Wenig Rohstoffe -25
    assert spring.value == pytest.approx(167.45)
    plain = score_info(Planet.objects.get(system=43, position=2).latest_geoscan, site)
    assert plain.value == pytest.approx(180.25)
    labels = [label for label, _ in plain.parts]
    assert labels == ["Eisendichte", "Chemiedichte", "Eisdichte / 2", "Lebensbedingungen / 4"]


def test_score_expression_matches_python(scans, real_scans):
    site = SiteSettings.load()
    site.rating_moon_points = 25
    site.save()
    planets = Planet.objects.annotate(db_score=score_expression(site, prefix="latest_geoscan__"))
    assert planets.count() == 7
    for planet in planets:
        assert planet.db_score == pytest.approx(score_info(planet.latest_geoscan, site).value), planet.coords


def test_moon_and_special_points_are_configurable(scans, real_scans):
    site = SiteSettings.load()
    site.rating_moon_points = 0
    site.rating_special_points = "gold = 100"
    site.save()
    gold = score_info(Planet.objects.get(system=42, position=5).latest_geoscan, site)
    assert gold.value == pytest.approx(362.25)
    moon = Planet.objects.get(system=99, position=1).latest_geoscan
    assert moon.has_moon
    assert "Mond" not in [label for label, _ in score_info(moon, site).parts]


def test_scan_list_has_no_rating_points_or_ice_columns(member_client, real_scans):
    """Rating and points depend on the purpose, new scans have no ice amount: not in the list."""
    body = member_client.get(reverse("scan_list")).content.decode()
    for text in ("Bewertung", "Eisvork.", "So wird bewertet", "sort=score", "sort=ice"):
        assert text not in body
    # old links and presets with removed parameters still work; the parameters are ignored
    body = member_client.get(reverse("scan_list"), {"min_score": 200, "rating": "weak"}).content.decode()
    assert "3:42:5" in body and "3:43:2" in body


@pytest.mark.parametrize("sort", ["reserved_by", "reserved_until", "iron", "chem", "icedens", "gravity", "age"])
def test_scan_list_sort_links_keep_the_filters(member_client, real_scans, sort):
    body = member_client.get(reverse("scan_list"), {"sort": sort, "special": "gold"}).content.decode()
    assert "3:42:5" in body and "3:43:2" not in body  # the filter still applies
    assert f"sort={sort}" in body


def test_scan_cards_fold_column_filters_on_phones(member_client, real_scans):
    body = member_client.get(reverse("scan_list")).content.decode()
    assert "data-toggle-filters" in body and "filters-open" not in body
    body = member_client.get(reverse("scan_list"), {"min_iron": 10}).content.decode()
    assert "scan-cards filters-open" in body and "Spaltenfilter (aktiv)" in body
    body = member_client.get(reverse("scan_list"), {"galaxy": 3}).content.decode()
    assert "filters-open" not in body


def test_planet_detail_shows_breakdown(member_client, real_scans):
    body = member_client.get(reverse("planet_detail", args=[3, 42, 5])).content.decode()
    assert "Punkte (aktueller Scan)" in body
    assert "Gold: 30,0" in body


def test_rating_stats_command(real_scans, scans):
    out = StringIO()
    call_command("rating_stats", stdout=out)
    text = out.getvalue()
    assert "6 mit Punkten, 1 Eisquellen, 0 ohne Messwerte" in text
    # 167.45, 180.25, 210.5, 258.5, 262.5, 292.25
    assert "Minimum 167 · Median 234 · Mittelwert 229 · Maximum 292" in text
    assert "sehr gut      3  (50%)" in text
    assert "mittel        3  (50%)" in text
    assert "schwach       0  (0%)" in text
    out = StringIO()
    call_command("rating_stats", "--galaxy", "3", "--step", "50", stdout=out)
    text = out.getvalue()
    assert "3 mit Punkten" in text and "Galaxie 3" in text
    assert "150–199" in text


def test_scan_highscore(member_client, member, make_user, scans):
    other = make_user("zweiter")
    submit(fixture_text("galaxy_system_2026-12-09.txt"), other)
    submit("kein Spieltext", other)  # not recognized: does not count
    response = member_client.get(reverse("scan_highscore"))
    assert response.status_code == 200
    ranking = response.context["ranking"]
    assert [row["user"] for row in ranking] == [member, other]
    assert ranking[0]["geoscans"] == 4 and ranking[0]["pastes"] == 3
    assert (ranking[1]["geoscans"], ranking[1]["systems"], ranking[1]["pastes"]) == (0, 1, 1)
    Paste.objects.filter(submitted_by=member).update(submitted_at=timezone.now() - timedelta(days=10))
    ranking = member_client.get(reverse("scan_highscore"), {"period": "7"}).context["ranking"]
    assert [row["user"] for row in ranking] == [other]
    ranking = member_client.get(reverse("scan_highscore"), {"period": "all"}).context["ranking"]
    assert ranking[0]["user"] == member


# --- saved filter presets -----------------------------------------------------------------------


def test_save_and_load_preset(member_client, member, scans):
    data = {"name": "Gute", "min_life": "110", "galaxy": "", "sort": "life", "page": "3"}
    response = member_client.post(reverse("scan_preset_save"), data)
    preset = FilterPreset.objects.get(user=member)
    assert preset.query == "min_life=110&sort=life" and not preset.is_default
    assert response.url.endswith("?min_life=110&sort=life")
    body = member_client.get(reverse("scan_list"), {"min_life": "110", "sort": "life"}).content.decode()
    assert 'class="chip active" href="?min_life=110&amp;sort=life"' in body
    # same name overwrites
    member_client.post(reverse("scan_preset_save"), {"name": "Gute", "min_life": "120"})
    assert FilterPreset.objects.get(user=member).query == "min_life=120"


def test_default_preset_loads_on_plain_list(member_client, member, scans):
    member_client.post(reverse("scan_preset_save"), {"name": "A", "galaxy": "2", "is_default": "on"})
    member_client.post(reverse("scan_preset_save"), {"name": "B", "min_life": "110", "is_default": "on"})
    assert list(FilterPreset.objects.filter(is_default=True).values_list("name", flat=True)) == ["B"]
    response = member_client.get(reverse("scan_list"))
    assert response.status_code == 302 and response.url.endswith("?min_life=110")
    assert member_client.get(reverse("scan_list"), {"alle": ""}).status_code == 200
    preset = FilterPreset.objects.get(name="B")
    member_client.post(reverse("scan_preset_default", args=[preset.pk]))
    assert not FilterPreset.objects.filter(is_default=True).exists()
    assert member_client.get(reverse("scan_list")).status_code == 200


def test_presets_are_personal(client, member, make_user, scans):
    preset = FilterPreset.objects.create(user=member, name="Meins", query="galaxy=2")
    other = make_user("anderer")
    client.force_login(other)
    assert "Meins" not in client.get(reverse("scan_list")).content.decode()
    assert client.post(reverse("scan_preset_delete", args=[preset.pk])).status_code == 404
    assert client.post(reverse("scan_preset_default", args=[preset.pk])).status_code == 404
    client.force_login(member)
    client.post(reverse("scan_preset_delete", args=[preset.pk]))
    assert not FilterPreset.objects.exists()


def test_guest_cannot_save_presets(client, guest, scans):
    client.force_login(guest)
    assert "Filter speichern" not in client.get(reverse("scan_list")).content.decode()
    assert client.post(reverse("scan_preset_save"), {"name": "X"}).status_code == 403
    assert not FilterPreset.objects.exists()


def test_htmx_refreshes_preset_bar(member_client, member, scans):
    FilterPreset.objects.create(user=member, name="Leben", query="min_life=110")
    response = member_client.get(reverse("scan_list"), {"min_life": "110"}, HTTP_HX_REQUEST="true")
    body = response.content.decode()
    assert 'id="preset-bar" class="preset-bar" hx-swap-oob="true"' in body
    assert 'name="min_life" value="110"' in body and "chip active" in body


# --- colonizable gravity range ------------------------------------------------------------------


def coords_in(response):
    return {planet.coords for planet, _, _ in response.context["rows"]}


def test_fits_me_filters_by_profile_gravity(member_client, member, scans):
    gravities = {p.coords: p.latest_geoscan.gravity for p in Planet.objects.select_related("latest_geoscan")}
    member.gravity_min, member.gravity_max = 0.9, 1.1
    member.save()
    response = member_client.get(reverse("scan_list"), {"fits_me": "on"})
    expected = {c for c, g in gravities.items() if g is not None and 0.9 <= g <= 1.1}
    assert expected and coords_in(response) == expected
    member.gravity_min = None  # open lower bound
    member.save()
    response = member_client.get(reverse("scan_list"), {"fits_me": "on"})
    assert coords_in(response) == {c for c, g in gravities.items() if g is not None and g <= 1.1}


def test_fits_me_hides_planets_with_an_owner(member_client, member, scans):
    from django.utils import timezone

    from universe.models import Occupation, Player

    member.gravity_min, member.gravity_max = 0, 5
    member.save()
    before = coords_in(member_client.get(reverse("scan_list"), {"fits_me": "on"}))
    taken = Planet.objects.get(galaxy=2, system=99, position=7)
    Occupation.objects.create(planet=taken, owner=Player.objects.create(name="SpielerA"), seen_at=timezone.now())
    after = coords_in(member_client.get(reverse("scan_list"), {"fits_me": "on"}))
    assert taken.coords in before and after == before - {taken.coords}


def test_fits_me_is_disabled_without_range(member_client, member, scans):
    response = member_client.get(reverse("scan_list"), {"fits_me": "on"})
    assert len(coords_in(response)) == Planet.objects.count()
    assert "Erst im Profil den Gravitationsbereich eintragen" in response.content.decode()


def test_profile_gravity_range(member_client, member):
    url = reverse("profile")
    response = member_client.post(url, {"home_planet": "", "gravity_min": "0,8", "gravity_max": "1,6"})
    assert response.status_code == 302
    member.refresh_from_db()
    assert (member.gravity_min, member.gravity_max) == (0.8, 1.6)
    response = member_client.post(url, {"home_planet": "", "gravity_min": "2", "gravity_max": "1"})
    assert response.status_code == 200 and "Muss mindestens so groß sein" in response.content.decode()
    member_client.post(url, {"home_planet": "", "gravity_min": "", "gravity_max": ""})
    member.refresh_from_db()
    assert not member.has_gravity_range


def test_no_specials_text_is_shortened(member_client, real_scans):
    from core.templatetags.iudb import short_specials

    assert short_specials("Keine weiteren besonderen Eigenschaften.") == "keine Eigenschaften"
    assert short_specials("Goldi") == "Goldi"
    assert short_specials(None) == ""
    body = member_client.get(reverse("scan_list")).content.decode()
    assert "Keine weiteren besonderen Eigenschaften" not in body
    assert "keine Eigenschaften" in body


def test_property_spellings_are_merged():
    from scans.specials import clean_special, special_names

    assert {clean_special(n) for n in ("*Wenig Rohstoffe", "wenig Rohstoffe", " * Wenig Rohstoffe")} == {
        "Wenig Rohstoffe"
    }
    assert special_names("* Toxisch, natürliche Quelle (50/h)") == ["Toxisch", "Natürliche Quelle"]
    from scans.specials import display_special

    assert clean_special("Radioktiv") == "Radioaktiv"
    assert clean_special("Planetarer Ring 3:95:") == "Planetarer Ring"
    assert clean_special("Jetzt aktualisieren") == ""
    assert clean_special("Eine neue Spielversion steht bereit.") == ""
    assert clean_special("IceUniverse – Update verfügbar") == ""
    assert clean_special("Später") == ""
    assert clean_special("Gelber Nebel") == "Gelber Nebel"
    # quantities stay for natural sources and natives only
    assert display_special("Natürliche Quelle (50/h)") == "Natürliche Quelle (50/h)"
    assert display_special("Wasser durch Ureinwohner (39/h)") == "Wasser durch Ureinwohner (39/h)"


def test_unticked_nebula_hides_planets_of_that_solar_system(member_client, real_scans):
    from universe.models import SolarSystem

    plain = Planet.objects.get(system=43, position=2)
    SolarSystem.objects.create(galaxy=plain.galaxy, system=43, feature="Grüner Nebel")
    body = member_client.get(reverse("scan_list"), {"ohne": ["Grüner Nebel"]}).content.decode()
    assert plain.coords not in body and "3:42:5" in body
