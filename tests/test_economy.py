"""Planet status from the sidebar, production overview, transport reports and transfers."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import SiteSettings
from economy.models import PlanetStatus
from ingest.models import Paste
from ingest.parsers.base import detect
from ingest.parsers.planet_status import parse_status
from ingest.parsers.transport_report import TransportReportParser
from ingest.services import process, submit
from logistics.models import Delivery, Order, OrderLine, Transfer
from techtree.models import Resource

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

OVERVIEW = "research_overview_2026-12-09.txt"
OWN_SYSTEM = "galaxy_system_own_2026-12-10.txt"
TRANSPORT = "transport_report_2026-12-09.txt"


# --- planet status parser -----------------------------------------------------------------------


def test_planet_status_parser():
    data = parse_status(fixture_text(OVERVIEW))
    assert (data["galaxy"], data["system"], data["position"], data["planet_name"]) == (3, 42, 3, "Homeworld")
    assert data["resources"]["Eisen"] == {"amount": 7163, "per_hour": 330.0}
    assert data["resources"]["Eis"] == {"amount": 176, "per_hour": -0.8, "percent": 0.7}
    assert data["resources"]["Credits"]["amount"] == 26359
    assert data["population"] == {"free": 100, "total": 2250, "max": 2250}
    assert (data["satisfaction"], data["satisfaction_per_hour"], data["fp_per_hour"]) == (100.0, 0.1, 487.31)
    assert data["storage"]["Eisen"] is None and data["storage"]["Chemie"] == 25000
    assert data["storage"]["Eis/Wasser"] == 5000 and data["bunker"]["Stahl"] == 250


def test_planet_status_parser_decimal_rates():
    data = parse_status(fixture_text(OWN_SYSTEM))
    assert data["position"] == 8
    assert data["resources"]["Energie"]["per_hour"] == 181.7
    assert data["resources"]["Eis"]["per_hour"] == 5.9
    assert data["fp_per_hour"] == 508.5


def test_text_without_sidebar_has_no_status():
    assert parse_status(fixture_text("synthetic_geo_report_new.txt")) is None


# --- storing ------------------------------------------------------------------------------------


def test_every_paste_updates_the_planet_status(member):
    result = submit(fixture_text(OVERVIEW), member)
    assert result.paste.parser_key == "research_overview"
    labels = [entry["label"] for entry in result.paste.result]
    assert labels[-1] == "Planetenstatus 3:42:3"
    status = PlanetStatus.objects.get()
    assert (status.user, status.coords, status.is_latest) == (member, "3:42:3", True)
    assert status.resources["eisen"]["per_hour"] == 330.0
    assert status.resources["eis"]["storage"] == 5000 and status.resources["wasser"]["storage"] == 5000
    assert status.resources["eisen"]["unlimited"] is True and status.resources["eisen"]["bunker"] == 500
    process(result.paste)  # reparse is idempotent
    assert PlanetStatus.objects.count() == 1


def test_page_without_parser_is_kept_as_planet_status(member):
    text = fixture_text(OVERVIEW)
    sidebar_only = text[: text.index("Notizblock") + len("Notizblock")] + "\nProduktion & Verbrauch\n"
    paste = submit(sidebar_only, member).paste
    assert (paste.parser_key, paste.status) == ("planet_status", Paste.Status.OK)
    assert PlanetStatus.objects.filter(user=member).exists()


def test_latest_snapshot_wins(member):
    old = submit(fixture_text(OVERVIEW), member).paste
    new = submit(fixture_text(OVERVIEW).replace("7163", "9999"), member).paste
    assert PlanetStatus.objects.get(is_latest=True).paste == new
    # reprocessing the older paste does not make it the latest again
    Paste.objects.filter(pk=old.pk).update(submitted_at=timezone.now() - timedelta(days=1))
    old.refresh_from_db()
    process(old)
    assert PlanetStatus.objects.get(is_latest=True).paste == new


# --- overview page ------------------------------------------------------------------------------


def test_economy_overview(member_client, member):
    submit(fixture_text(OVERVIEW), member)
    content = member_client.get(reverse("economy_overview")).content.decode()
    assert "3:42:3" in content and "Eisen" in content and "7.163" in content and "+330,0/h" in content


def test_fp_per_hour_is_global_not_summed(member_client, member):
    submit(fixture_text(OVERVIEW), member)  # 487,31 FP/h
    submit(fixture_text(OWN_SYSTEM), member)  # 508,5 FP/h, newer
    statuses = PlanetStatus.objects.filter(user=member, is_latest=True)
    assert statuses.count() == 2
    newest = statuses.order_by("-seen_at", "-pk").first().fp_per_hour
    response = member_client.get(reverse("economy_overview"))
    assert response.context["fp_total"] == newest == PlanetStatus.research_rate(member)


def test_guests_need_the_site_setting(client, guest):
    client.force_login(guest)
    assert client.get(reverse("economy_overview")).status_code == 403
    assert client.get(reverse("transfer_list")).status_code == 403
    assert "Wirtschaft</a>" not in client.get(reverse("home")).content.decode()
    site = SiteSettings.load()
    site.guests_see_economy = True
    site.save()
    assert client.get(reverse("economy_overview")).status_code == 200
    assert client.get(reverse("transfer_list")).status_code == 200


# --- transport reports --------------------------------------------------------------------------


def test_transport_report_parser():
    text = fixture_text(TRANSPORT)
    assert detect(text).key == "transport_report"
    (record,) = TransportReportParser().parse(text).records
    data = record.data
    assert (data["sender"], data["receiver"], data["start"], data["target"]) == (
        "SpielerA",
        "SpielerB",
        [3, 94, 3],
        [3, 42, 3],
    )
    assert data["sent_at"].strftime("%d.%m.%Y %H:%M:%S") == "09.12.2026 02:06:24"
    assert data["status"] == "Fracht vollständig übergeben" and data["mission"] == "Eingehend"
    assert data["cargo"] == [{"resource": "Chemische Elemente", "delivered": 1000, "expired": 0, "returned": 0}]


def test_transport_is_stored_once(make_user):
    sender, receiver = make_user("SpielerA"), make_user("spielerb")
    first = submit(fixture_text(TRANSPORT), receiver).paste
    # the sender pastes the same transport from their own report
    submit(fixture_text(TRANSPORT).replace("Eingehend", "Ausgehend"), sender)
    transfer = Transfer.objects.get()
    assert (transfer.sender, transfer.receiver, transfer.paste) == (sender, receiver, first)
    (item,) = transfer.items.all()
    assert (item.resource.key, item.delivered) == ("chemie", 1000)


def _order(user, quantity=1500):
    order = Order.objects.create(requester=user, galaxy=3, system=42, position=3)
    OrderLine.objects.create(order=order, resource=Resource.for_name("Chemie"), quantity=quantity)
    return order


def test_transport_is_booked_on_matching_order(make_user):
    sender, receiver = make_user("SpielerA"), make_user("SpielerB")
    order = _order(receiver)
    paste = submit(fixture_text(TRANSPORT), receiver).paste
    delivery = Delivery.objects.get()
    assert (delivery.supplier, delivery.quantity, delivery.line.order) == (sender, 1000, order)
    assert "Bestellung #" in paste.result[0]["message"]
    # reparse and the other side's paste book nothing more
    process(paste)
    submit(fixture_text(TRANSPORT).replace("Eingehend", "Ausgehend"), sender)
    assert Delivery.objects.count() == 1


def test_transport_booking_is_capped_and_completes_order(make_user):
    make_user("SpielerA")
    order = _order(make_user("SpielerB"), quantity=600)
    submit(fixture_text(TRANSPORT), order.requester)
    order.refresh_from_db()
    assert Delivery.objects.get().quantity == 600
    assert order.status == Order.Status.DONE


def test_transport_not_booked_when_ambiguous_or_unknown_sender(make_user):
    receiver = make_user("SpielerB")
    _order(receiver), _order(receiver)
    submit(fixture_text(TRANSPORT), receiver)
    assert not Delivery.objects.exists()  # sender is no member, and two orders match


def test_deleted_booking_is_not_recreated_by_reparse(client, make_user):
    sender, receiver = make_user("SpielerA"), make_user("SpielerB")
    _order(receiver)
    paste = submit(fixture_text(TRANSPORT), receiver).paste
    client.force_login(sender)
    client.post(reverse("delivery_delete", args=[Delivery.objects.get().pk]))
    process(paste)
    assert not Delivery.objects.exists()


def test_transfer_list(member_client, make_user):
    make_user("SpielerA"), make_user("SpielerB")
    submit(fixture_text(TRANSPORT), make_user("dritter"))
    content = member_client.get(reverse("transfer_list"), {"period": "all"}).content.decode()
    assert "SpielerA" in content and "1.000" in content and "Chemie" in content
    recent = member_client.get(reverse("transfer_list"), {"period": "7"})
    assert recent.status_code == 200


def test_phone_copy_without_active_planet_is_matched_by_values(member):
    """The phone copy has no "AKTIVER PLANET"; its amounts fit the planet of the PC copy."""
    submit(fixture_text("galaxy_system_pc_2026-12-21.txt"), member)
    pc = PlanetStatus.objects.get(user=member)
    assert pc.coords == "3:42:3"
    assert pc.resources["vv4a"]["bunker"] == 0 and "a" not in pc.resources  # "🔷 VV4A 0" in the bunker
    result = submit(fixture_text("galaxy_system_handy_2026-12-21.txt"), member)
    assert "Planetenstatus ?" in [entry["label"] for entry in result.paste.result]
    latest = PlanetStatus.objects.get(user=member, is_latest=True)
    assert latest.paste_id == result.paste.pk and latest.coords == "3:42:3"
    assert latest.resources["eisen"]["amount"] == 2479


def test_phone_copy_is_not_matched_to_a_planet_with_other_values(member):
    submit(fixture_text("galaxy_system_pc_2026-12-21.txt"), member)
    PlanetStatus.objects.filter(user=member).update(
        resources={
            "eisen": {"amount": 90000, "per_hour": 10},
            "stahl": {"amount": 1, "per_hour": 0},
            "chemie": {"amount": 1, "per_hour": 0},
            "credits": {"amount": 1, "per_hour": 0},
        }
    )
    result = submit(fixture_text("galaxy_system_handy_2026-12-21.txt"), member)
    assert PlanetStatus.objects.filter(paste=result.paste).count() == 0


def test_phone_only_member_assigns_the_planet_by_hand(member, member_client):
    """No earlier status to compare with: the economy page offers to assign the planet."""
    member.home_planet = "3:42:3"
    member.save()
    result = submit(fixture_text("galaxy_system_handy_2026-12-21.txt"), member)
    paste = result.paste
    assert not PlanetStatus.objects.filter(paste=paste).exists()
    page = member_client.get(reverse("economy_overview")).content.decode()
    assert "Nicht zugeordnete Planetenstände" in page and f"Text #{paste.pk}" in page
    assert "3:42:3 (Heimatplanet laut Profil)" in page

    member_client.post(reverse("economy_assign", args=[paste.pk]), {"coords": "3:42:3", "coords_text": ""})
    status = PlanetStatus.objects.get(paste=paste)
    assert (status.user, status.coords) == (member, "3:42:3")
    assert status.resources["eisen"]["amount"] == 2479
    paste.refresh_from_db()
    assert any("von Hand zugeordnet" in (entry.get("message") or "") for entry in paste.result)
    assert "Nicht zugeordnete Planetenstände" not in member_client.get(reverse("economy_overview")).content.decode()

    process(paste)  # reparse keeps the assignment
    assert PlanetStatus.objects.get(paste=paste).coords == "3:42:3"


def test_only_own_pastes_can_be_assigned(member, make_user, client):
    paste = submit(fixture_text("galaxy_system_handy_2026-12-21.txt"), member).paste
    other = make_user("andere")
    client.force_login(other)
    response = client.post(reverse("economy_assign", args=[paste.pk]), {"coords_text": "3:42:3"})
    assert response.status_code == 404
    assert not PlanetStatus.objects.filter(paste=paste).exists()


OVERVIEW_2026 = "planet_overview_2026-12-21.txt"


COLONY_2026 = "planet_overview_colony_2026-12-21.txt"


def _without_overview(name):
    """A copy cut before PLANETENÜBERSICHT: only the sidebar names the active planet."""
    text = fixture_text(name)
    return text[: text.index("PLANETENÜBERSICHT")]


def test_home_world_and_colony_from_the_planet_overview():
    """Same page of one account, once with the home world and once with the colony active."""
    home = parse_status(fixture_text(OVERVIEW_2026))
    assert (home["galaxy"], home["system"], home["position"], home["planet_name"]) == (3, 76, 10, "Polarstadt")
    assert home["resources"]["Eisen"] == {"amount": 20748, "per_hour": 840.0}
    colony = parse_status(fixture_text(COLONY_2026))
    assert (colony["galaxy"], colony["system"], colony["position"], colony["planet_name"]) == (3, 77, 1, "Eisblume")
    assert (colony["active_object_type"], colony["resources"]["Eisen"]["amount"]) == ("Kolonie", 12450)


def test_active_planet_with_dashes():
    """Sidebar since 2026-12-29: "AKTIVER PLANET / 3-97-5 Moep (Heimatwelt) / 1 eigene Planeten"."""
    data = parse_status(fixture_text("buildings_dash_planet_2026-12-29.txt"))
    assert (data["galaxy"], data["system"], data["position"], data["planet_name"]) == (3, 42, 3, "Homeworld")
    assert data["active_object_type"] == "Heimatwelt" and data["own_planet_count"] == 1
    assert data["resources"]["Eisen"] == {"amount": 29696, "per_hour": 978.0}


def test_active_planet_among_several_own_planets():
    """Sidebar of 2026-12-29 with three planets: the list names all of them, the active one follows below."""
    text = fixture_text("planet_overview_multi_2026-12-29.txt")
    data = parse_status(text)
    assert (data["galaxy"], data["system"], data["position"], data["planet_name"]) == (3, 77, 1, "Eisblume")
    assert (data["active_object_type"], data["own_planet_count"]) == ("Kolonie", 3)
    assert "homeworld_name" not in data
    # the home world active: its entry in the list
    home = text.replace("◈\nKolonie\nEisblume", "◈\nHeimatwelt\nNordstern").replace(
        "[3:77:1] Eisblume", "[3:42:3] Nordstern"
    )
    data = parse_status(home)
    assert (data["galaxy"], data["system"], data["position"], data["homeworld_name"]) == (3, 42, 3, "Nordstern")


def test_economy_page_without_sidebar(member):
    """Page "Wirtschaft" copied without the sidebar (2026-12-30): the planet status of the named planet,
    storage and satisfaction kept from its previous status."""
    text = fixture_text("economy_overview_2026-12-30.txt")
    assert detect(text).key == "economy_overview"
    first = submit(fixture_text(OVERVIEW), member).paste
    PlanetStatus.objects.filter(paste=first).update(planet_name="Eisblume")
    result = submit(text, member)
    assert result.paste.parser_key == "economy_overview"
    status = PlanetStatus.objects.get(paste=result.paste)
    assert (status.coords, status.is_latest) == ("3:42:3", True)
    assert status.resources["eisen"]["amount"] == 30037 and status.resources["eisen"]["per_hour"] == 1290.0
    assert status.resources["credits"]["amount"] == 12200
    assert status.resources["eis"]["storage"] == 5000
    assert status.satisfaction == PlanetStatus.objects.get(paste=first).satisfaction


def test_unknown_planet_says_what_is_needed(member):
    result = submit(fixture_text("economy_overview_2026-12-30.txt"), member)
    message = result.paste.result[0]["message"]
    assert result.paste.result[0]["status"] == "skipped"
    assert "„Eisblume“ passt zu keinem bekannten Planeten" in message and "bekannt: noch keiner" in message
    assert "PLANETENÜBERSICHT" in message and not PlanetStatus.objects.exists()


def test_economy_page_for_a_planet_seen_in_the_system_view(member):
    """A new colony known only from a system view (owner = the member): the economy page naming it is stored."""
    from scans.models import Planet
    from universe.models import Occupation, Player

    planet = Planet.objects.create(galaxy=3, system=65, position=2)
    owner = Player.objects.create(name=member.username)
    Occupation.objects.create(planet=planet, owner=owner, planet_name="Eisblume", seen_at=timezone.now())
    result = submit(fixture_text("economy_overview_2026-12-30.txt"), member)
    assert result.paste.result[0]["status"] == "created"
    assert PlanetStatus.objects.get(paste=result.paste).coords == "3:65:2"


def test_page_naming_another_planet_does_not_overwrite(member):
    """Only planet known, the page names another one (a new colony): skipped, not stored on the known planet."""
    first = submit(fixture_text(OVERVIEW), member).paste
    PlanetStatus.objects.filter(paste=first).update(planet_name="Altwelt")
    # no coordinates, "1 eigene Planeten", home world "Homeworld"
    result = submit(fixture_text("research_overview_inline_2026-12-29.txt"), member)
    sidebar = result.paste.result[-1]
    assert sidebar["status"] == "skipped" and "„Homeworld“ passt zu keinem bekannten Planeten" in sidebar["message"]
    assert PlanetStatus.objects.get().planet_name == "Altwelt"


def test_name_only_with_coordinates(member):
    """A planet found without coordinates keeps its name; a page with coordinates renames it."""
    first = submit(fixture_text(OVERVIEW), member).paste
    PlanetStatus.objects.filter(paste=first).update(planet_name="Altwelt")
    # no coordinates, same amounts trend: found as the only planet by "1 eigene Planeten" would rename it
    text = fixture_text("research_overview_inline_2026-12-29.txt").replace("Homeworld", "Altwelt")
    result = submit(text, member)
    assert result.paste.result[-1]["status"] in ("created", "updated")
    assert set(PlanetStatus.objects.values_list("planet_name", flat=True)) == {"Altwelt"}


def test_overview_shows_the_name_of_the_system_view(member_client, member):
    from scans.models import Planet
    from universe.models import Occupation, Player

    submit(fixture_text(OVERVIEW), member)
    PlanetStatus.objects.update(planet_name="Falsch")
    planet = Planet.objects.create(galaxy=3, system=42, position=3)
    Occupation.objects.create(
        planet=planet, owner=Player.objects.create(name=member.username), planet_name="Richtig", seen_at=timezone.now()
    )
    page = member_client.get(reverse("economy_overview")).content.decode()
    assert "Richtig" in page and "Falsch" not in page


def test_planet_of_a_system_view_is_listed(member_client, member):
    """A colony seen in a system view is listed under its owner before any status (no amounts)."""
    from scans.models import Planet
    from universe.models import Occupation, Player

    submit(fixture_text(OVERVIEW), member)
    Occupation.objects.create(
        planet=Planet.objects.create(galaxy=3, system=65, position=2),
        owner=Player.objects.create(name=member.username),
        planet_name="Kolonie Neu",
        seen_at=timezone.now(),
    )
    page = member_client.get(reverse("economy_overview")).content.decode()
    assert "3:65:2" in page and "Kolonie Neu" in page and "noch kein Stand" in page
    rows = {r["user"].username: r for r in member_client.get(reverse("parser_status")).context["rows"]}
    assert "3:65:2" in [p["coords"] for p in rows[member.username]["planets"]]


def test_member_with_only_system_view_planets_is_grouped(member_client, make_user):
    """A member without any status but several planets in system views gets one folded group (user, 2026-12-30)."""
    from scans.models import Planet
    from universe.models import Occupation, Player

    other = make_user("Leprechaun")
    owner = Player.objects.create(name="Leprechaun")
    for pos, name in ((2, "Sauerbraten"), (9, "Bratkartoffel")):
        planet = Planet.objects.create(galaxy=3, system=87, position=pos)
        Occupation.objects.create(planet=planet, owner=owner, planet_name=name, seen_at=timezone.now())
    response = member_client.get(reverse("economy_overview"))
    group = next(m for m in response.context["members"] if m["user"] == other)
    assert group["collapsible"] and len(group["rows"]) == 2
    assert "2 Planeten" in response.content.decode()


def test_phone_economy_page_goes_to_the_planet_of_the_system_view(member):
    """Phone copy with sidebar and "Wirtschaftsübersicht von Polarstadt": the system view decides, even when a
    wrongly named status of the home world carries that name."""
    from scans.models import Planet
    from universe.models import Occupation, Player

    owner = Player.objects.create(name=member.username)
    for coords, name in (((3, 66, 8), "Eisblume"), ((3, 65, 2), "Polarstadt")):
        planet = Planet.objects.create(galaxy=coords[0], system=coords[1], position=coords[2])
        Occupation.objects.create(planet=planet, owner=owner, planet_name=name, seen_at=timezone.now())
    wrong = submit(fixture_text(OVERVIEW), member).paste
    PlanetStatus.objects.filter(paste=wrong).update(galaxy=3, system=66, position=8, planet_name="Polarstadt")
    result = submit(fixture_text("economy_overview_phone_2026-12-30.txt"), member)
    assert result.paste.parser_key == "economy_overview" and len(result.paste.result) == 1
    status = PlanetStatus.objects.get(paste=result.paste)
    assert status.coords == "3:65:2" and status.satisfaction == 98.34
    assert status.resources["energie"]["storage"] == 10000


def test_wrong_automatic_match_is_corrected_on_reparse(member):
    """A page once put on the wrong planet automatically moves on reparse; the old planet shows its previous
    status again (user, 2026-12-30: Aurora on 3:66:8)."""
    from scans.models import Planet
    from universe.models import Occupation, Player

    home = submit(fixture_text(OVERVIEW), member).paste
    PlanetStatus.objects.filter(paste=home).update(planet_name="Eisblume")
    page = submit(fixture_text("economy_overview_phone_2026-12-30.txt"), member).paste
    # as stored by the old rules: on the home world
    PlanetStatus.objects.update_or_create(
        paste=page,
        defaults={"user": member, "galaxy": 3, "system": 42, "position": 3, "seen_at": page.submitted_at},
    )
    PlanetStatus.mark_latest(3, 42, 3)
    assert not PlanetStatus.objects.get(paste=home).is_latest
    Occupation.objects.create(
        planet=Planet.objects.create(galaxy=3, system=65, position=2),
        owner=Player.objects.create(name=member.username),
        planet_name="Polarstadt",
        seen_at=timezone.now(),
    )
    process(page)
    assert PlanetStatus.objects.get(paste=page).coords == "3:65:2"
    assert PlanetStatus.objects.get(paste=home).is_latest


def test_sidebar_with_lines_run_together():
    """PC copy of 2026-12-29: "⛓️ Eisen(+978/h)29720", "LAGER🧪 Chemie 10.000…", no coordinates."""
    data = parse_status(fixture_text("research_overview_inline_2026-12-29.txt"))
    assert data["resources"]["Eisen"] == {"amount": 29720, "per_hour": 978.0}
    assert data["resources"]["Eis"] == {"amount": 682, "per_hour": 97.5, "percent": 99.33}
    assert (data["satisfaction"], data["fp_per_hour"]) == (86.81, 737.1)
    assert data["research"] == {"name": "exterrestrisches Siedeln", "fp_done": 8253.8, "fp_total": 25000.0}
    assert data["storage"] == {"Chemie": 10000, "Eis/Wasser": 5000, "Energie": 20000}
    assert data["bunker"]["Eisen"] == 500 and data["population"] == {"free": 90, "total": 3650, "max": 3650}
    assert "galaxy" not in data and data["homeworld_name"] == "Homeworld" and data["own_planet_count"] == 1


def test_build_status_does_not_name_the_active_planet():
    """AUSBAUSTATUS lists both planets in the same order on both copies (user, 2026-12-21)."""
    colony = parse_status(_without_overview(COLONY_2026))
    assert "galaxy" not in colony and colony["active_planet_name"] == "Eisblume"


def test_colony_is_recognised_by_name_once_it_was_stored(member):
    submit(fixture_text(COLONY_2026), member)  # with planet overview: 3:77:1 Eisblume
    later = submit(_without_overview(COLONY_2026).replace("12450", "12460"), member).paste
    assert PlanetStatus.objects.get(paste=later).coords == "3:77:1"


def test_colony_without_any_hint_is_assigned_by_hand_and_then_known(member, member_client):
    first = submit(_without_overview(COLONY_2026), member).paste
    assert not PlanetStatus.objects.filter(paste=first).exists()
    member_client.post(reverse("economy_assign", args=[first.pk]), {"coords_text": "3:77:1"})
    assert PlanetStatus.objects.get(paste=first).planet_name == "Eisblume"
    later = submit(_without_overview(COLONY_2026).replace("12450", "12470"), member).paste
    assert PlanetStatus.objects.get(paste=later).coords == "3:77:1"


def test_fleet_movements_do_not_name_the_active_planet():
    text = _without_overview(COLONY_2026).replace("Kolonie\nEisblume", "Kolonie\nFremdwelt")
    text += "EIGENE FLOTTENBEWEGUNGEN\n3-99-9 · Fremdwelt\n3-99-9\nFremdwelt\n"
    assert "galaxy" not in parse_status(text)


def test_member_with_several_planets_shows_a_total_row_that_folds_out(member_client, member):
    submit(fixture_text(OVERVIEW), member)
    submit(fixture_text(OWN_SYSTEM), member)
    content = member_client.get(reverse("economy_overview")).content.decode()
    assert content.count('class="member-total"') == 1
    assert "2 Planeten" in content and f'data-toggle-planets="{member.pk}"' in content
    assert content.count(f'data-planet-of="{member.pk}"') == 2  # planets are in the page, folded by CSS


def test_member_with_one_planet_has_no_total_row(member_client, member):
    submit(fixture_text(OVERVIEW), member)
    content = member_client.get(reverse("economy_overview")).content.decode()
    assert "member-total" not in content and "data-planet-of" not in content
