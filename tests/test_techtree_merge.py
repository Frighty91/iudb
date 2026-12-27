"""Duplicate tech items: a placeholder named after the game id and the item with its display name."""

import pytest

from logistics.models import Offer, OfferLine, Order, OrderLine
from sitting.models import SitterOrder
from techtree.handlers import _locate
from techtree.merge import base_name, merge_provisional_duplicates, named_match
from techtree.models import Cost, OwnedTech, Requirement, Resource, TechItem

pytestmark = pytest.mark.django_db

SHIP = TechItem.Kind.SHIP


def ship(name, game_id="", placeholder=False):
    return TechItem.objects.create(
        name=name, slug=TechItem.free_slug(name, SHIP), kind=SHIP, game_id=game_id, is_placeholder=placeholder
    )


def test_base_name():
    assert base_name("Systrans (Systemtransporter Klasse 1)") == "Systrans"
    assert base_name("Scout") == "Scout"
    assert base_name("Wo finde ich die besten Pornoseiten?") == "Wo finde ich die besten Pornoseiten?"


def test_api_placeholder_uses_the_item_with_display_name():
    named = ship("Systrans (Systemtransporter Klasse 1)")
    item = TechItem.get_or_placeholder("systrans", SHIP, "systrans")
    assert item.pk == named.pk
    named.refresh_from_db()
    assert named.game_id == "systrans"
    assert TechItem.objects.filter(kind=SHIP).count() == 1


def test_no_match_when_ambiguous_or_other_kind():
    ship("Crux (Systemtransporter Kolonisten)")
    ship("Crux (Zerstörer)")
    assert named_match(TechItem, "crux", SHIP) is None
    TechItem.objects.create(name="Lionheart", slug="lionheart", kind=TechItem.Kind.RESEARCH)
    assert named_match(TechItem, "lionheart", SHIP) is None


def test_page_with_display_name_takes_over_the_api_placeholder(member):
    placeholder = ship("crux", game_id="crux", placeholder=True)
    other = TechItem.objects.create(name="Kolonisierung", slug="kolonisierung")
    Requirement.objects.create(item=placeholder, requires=other, origin=other)
    # no item with the display name yet: the placeholder is adopted
    assert _locate("Crux (Systemtransporter Kolonisten)", SHIP, "").pk == placeholder.pk
    # an item with the display name exists as well: the placeholder is merged into it
    named = ship("Crux (Systemtransporter Kolonisten)")
    order = Order.objects.create(requester=member, galaxy=3, system=42, position=3)
    line = OrderLine.objects.create(order=order, ship=placeholder, quantity=2)
    assert _locate("Crux (Systemtransporter Kolonisten)", SHIP, "").pk == named.pk
    assert not TechItem.objects.filter(pk=placeholder.pk).exists()
    line.refresh_from_db()
    assert line.ship_id == named.pk
    assert Requirement.objects.filter(item=named, requires=other).exists()
    named.refresh_from_db()
    assert named.game_id == "crux"


def test_existing_duplicates_are_merged_without_losing_references(member, make_user):
    named = ship("Systrans (Systemtransporter Klasse 1)")
    provisional = ship("systrans", game_id="systrans", placeholder=True)
    lonely = ship("lurch systemtransporter klasse 2", game_id="lurch_systemtransporter_klasse_2", placeholder=True)
    eisen = Resource.for_name("Eisen")
    Cost.objects.create(item=named, resource=eisen, amount=100)
    Cost.objects.create(item=provisional, resource=eisen, amount=999)
    Cost.objects.create(item=provisional, resource=Resource.for_name("Stahl"), amount=50)
    other = make_user("zweiter")
    OwnedTech.objects.create(user=member, item=named)
    OwnedTech.objects.create(user=member, item=provisional)
    OwnedTech.objects.create(user=other, item=provisional, count=3)
    order = Order.objects.create(requester=member, galaxy=3, system=42, position=3)
    order_line = OrderLine.objects.create(order=order, ship=provisional, quantity=2)
    offer = Offer.objects.create(provider=member)
    offer_line = OfferLine.objects.create(offer=offer, ship=provisional, quantity=1)
    sitter_order = SitterOrder.objects.create(owner=member, kind=SitterOrder.Kind.SHIP, item=provisional)

    assert merge_provisional_duplicates(TechItem) == (1, 0)

    assert not TechItem.objects.filter(pk=provisional.pk).exists()
    assert TechItem.objects.filter(pk=lonely.pk).exists()  # nothing to merge with
    for row, field in ((order_line, "ship_id"), (offer_line, "ship_id"), (sitter_order, "item_id")):
        row.refresh_from_db()
        assert getattr(row, field) == named.pk
    assert {(c.resource.name, c.amount) for c in named.costs.all()} == {("Eisen", 100), ("Stahl", 50)}
    assert OwnedTech.objects.filter(item=named).count() == 2
    assert OwnedTech.objects.get(user=other, item=named).count == 3
    named.refresh_from_db()
    assert named.game_id == "systrans"
    assert set(TechItem.objects.filter(kind=SHIP).values_list("name", flat=True)) == {
        "lurch systemtransporter klasse 2",
        "Systrans (Systemtransporter Klasse 1)",
    }


def research(name):
    kind = TechItem.Kind.RESEARCH
    return TechItem.objects.create(name=name, slug=TechItem.free_slug(name, kind), kind=kind, category="Prototypen")


def test_ship_placeholder_takes_the_name_of_the_prototype_research():
    """The research overview lists ships as prototype research with their display name."""
    research("Crux (Systemtransporter Kolonisten)")
    item = TechItem.get_or_placeholder("crux", SHIP, "crux")
    assert (item.name, item.kind, item.game_id) == ("Crux (Systemtransporter Kolonisten)", SHIP, "crux")
    assert item.slug == "crux-systemtransporter-kolonisten-ship"
    # a page naming the ship later finds the same item
    assert TechItem.get_or_placeholder("Crux (Systemtransporter Kolonisten)", SHIP).pk == item.pk
    assert TechItem.objects.filter(kind=SHIP).count() == 1


def test_unlock_with_display_name_adopts_the_id_placeholder():
    placeholder = ship("lionheart", game_id="lionheart", placeholder=True)
    item = TechItem.get_or_placeholder("Lionheart (Zerstörer)", SHIP)
    assert item.pk == placeholder.pk and item.name == "Lionheart (Zerstörer)"


def test_existing_placeholders_are_renamed_from_the_research_overview():
    slayer = ship("slayer", game_id="slayer", placeholder=True)
    lurch = ship("lurch systemtransporter klasse 2", game_id="lurch_systemtransporter_klasse_2", placeholder=True)
    research("Slayer (Zerstörer)")
    research("Lurch (Systemtransporter Klasse 2)")
    assert merge_provisional_duplicates(TechItem) == (0, 2)
    slayer.refresh_from_db()
    lurch.refresh_from_db()
    assert (slayer.name, slayer.kind) == ("Slayer (Zerstörer)", SHIP)
    assert lurch.name == "Lurch (Systemtransporter Klasse 2)"
    assert TechItem.objects.filter(kind=TechItem.Kind.RESEARCH).count() == 2  # research stays separate


def test_text_page_placeholders_without_game_id_are_merged_or_renamed():
    """Prototype research pages name their ship "prototypen: slayer" (no game id)."""
    named = ship("Crux (Systemtransporter Kolonisten)")
    crux = ship("crux", placeholder=True)
    slayer = ship("slayer", placeholder=True)
    research("Slayer (Zerstörer)")
    kept = ship("Vendetta (Zerstörer)", placeholder=True)  # display name: not provisional
    assert merge_provisional_duplicates(TechItem) == (1, 1)
    assert not TechItem.objects.filter(pk=crux.pk).exists()
    slayer.refresh_from_db()
    assert slayer.name == "Slayer (Zerstörer)"
    assert TechItem.objects.filter(pk__in=[named.pk, kept.pk]).count() == 2


def test_research_page_unlock_uses_existing_ship():
    named = ship("Systrans (Systemtransporter Klasse 1)")
    assert TechItem.get_or_placeholder("systrans", SHIP).pk == named.pk


def test_all_prototypes_of_the_research_overview(member):
    """Names as in the user's tech tree (category "Prototypen", 2026-12-21)."""
    ship("Crux (Systemtransporter Kolonisten)")
    ship("Systrans (Systemtransporter Klasse 1)")
    for name in (
        "Crux (Systemtransporter Kolonisten)",
        "KIS-01 (Systemkolonieschiff)",
        "Lionheart (Korvette)",
        "Lurch (Systemtransporter Klasse 2)",
        "Scout",
        "Slayer (Zerstörer)",
        "Sonde X11",
        "Systrans (Systemtransporter Klasse 1)",
    ):
        research(name)
    for internal in (
        "crux",
        "systrans",
        "kis 01 systemkolonieschiff",
        "lionheart",
        "lurch systemtransporter klasse 2",
        "scout",
        "slayer",
        "sonde x11",
    ):
        ship(internal, placeholder=True)
    assert merge_provisional_duplicates(TechItem) == (2, 6)
    assert set(TechItem.objects.filter(kind=SHIP).values_list("name", flat=True)) == {
        "Crux (Systemtransporter Kolonisten)",
        "KIS-01 (Systemkolonieschiff)",
        "Lionheart (Korvette)",
        "Lurch (Systemtransporter Klasse 2)",
        "Scout",
        "Slayer (Zerstörer)",
        "Sonde X11",
        "Systrans (Systemtransporter Klasse 1)",
    }


def test_only_prototype_ships_are_offered(member_client):
    from django.urls import reverse

    from logistics.forms import orderable_ships
    from techtree.ships import offered_ships

    research("Slayer (Zerstörer)")
    research("Scout")
    slayer = ship("Slayer (Zerstörer)", placeholder=True)  # renamed placeholder, no ship page yet
    scout = ship("Scout")
    ship("Fantasie (Kreuzer)")  # no prototype: not offered
    ship("crux", placeholder=True)  # internal name: not offered
    assert list(offered_ships()) == [scout, slayer]
    assert list(orderable_ships()) == [scout, slayer]
    body = member_client.get(reverse("tech_list"), {"kind": SHIP}).content.decode()
    assert "Slayer (Zerstörer)" in body and "Fantasie" not in body and ">crux<" not in body


def test_without_prototypes_every_ship_with_display_name_is_offered():
    from techtree.ships import offered_ships

    systrans = ship("Systrans (Systemtransporter Klasse 1)")
    ship("systrans", placeholder=True)
    assert list(offered_ships()) == [systrans]


def test_ship_groups():
    from techtree.ships import group_by_ship_type, ship_group

    assert ship_group("Systrans (Systemtransporter Klasse 1)") == "Transporter Klasse 1"
    assert ship_group("Gorgol 9 (Hyperraumtransporter Klasse1)") == "Transporter Klasse 1"
    assert ship_group("Lurch (Systemtransporter Klasse 2)") == "Transporter Klasse 2"
    assert ship_group("Crux (Systemtransporter Kolonisten)") == "Koloschiffe"
    assert ship_group("KIS-01 (Systemkolonieschiff)") == "Koloschiffe"
    assert ship_group("Slayer (Zerstörer)") == "Kriegsschiffe"
    assert ship_group("Lionheart (Korvette)") == "Kriegsschiffe"
    assert ship_group("Sonde X11") == "Sonden"
    assert ship_group("Scout") == "Sonden"
    assert ship_group("Etwas Neues") == "Sonstige"
    names = ["Slayer (Zerstörer)", "Scout", "Lurch (Systemtransporter Klasse 2)"]
    names.append("Systrans (Systemtransporter Klasse 1)")
    assert [label for label, _ in group_by_ship_type(names, name=str)] == [
        "Transporter Klasse 1",
        "Transporter Klasse 2",
        "Kriegsschiffe",
        "Sonden",
    ]


def test_order_form_shows_ship_groups(member_client):
    from django.urls import reverse

    ship("Systrans (Systemtransporter Klasse 1)")
    ship("Slayer (Zerstörer)")
    body = member_client.get(reverse("order_create")).content.decode()
    positions = [body.index(text) for text in ("Transporter Klasse 1", "Systrans", "Kriegsschiffe", "Slayer")]
    assert positions == sorted(positions)


def test_placeholder_with_cut_off_name_is_dropped():
    from techtree.merge import drop_similar_placeholders

    research = TechItem.Kind.RESEARCH
    full_name = "Fängt mal wer den Müll wieder ein? Er rennt schon wieder weg!"
    full = TechItem.objects.create(name=full_name, slug=TechItem.free_slug(full_name, research), kind=research)
    short_name = "Fängt mal wer den Müll wieder ein? Er rennt"
    short = TechItem.objects.create(
        name=short_name, slug=TechItem.free_slug(short_name, research), kind=research, is_placeholder=True
    )
    other = TechItem.objects.create(name="Was mache ich heute Abend?", slug="abend", kind=research)
    Requirement.objects.create(item=other, requires=short, origin=other)
    assert drop_similar_placeholders(TechItem) == 1
    # the old entry is dropped with what only it had, not merged
    assert not TechItem.objects.filter(pk=short.pk).exists()
    assert not Requirement.objects.filter(item=other).exists()
    # a new cut-off mention uses the full item; short names are not matched
    assert TechItem.get_or_placeholder(short_name, research).pk == full.pk
    assert TechItem.get_or_placeholder("Fängt mal", research).pk != full.pk
    # slightly different spelling: punctuation, case, one letter
    assert TechItem.get_or_placeholder("Fängt mal wer den Müll wieder ein, er rent", research).pk == full.pk
    # but not a different number or word
    from techtree.merge import full_name_match

    TechItem.objects.create(name="Systemtransporter Klasse 2", slug="st2", kind=research)
    assert full_name_match(TechItem, "Systemtransporter Klasse 1", research) is None
    TechItem.objects.create(name="Kolonie auf eisigen Planeten", slug="eis", kind=research)
    assert full_name_match(TechItem, "Kolonie auf felsigen Planeten", research) is None
