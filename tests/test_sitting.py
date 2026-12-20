"""Sitting: sitter orders, standing orders, history, points and the access placeholder."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import SiteSettings
from sitting.models import POINTS_DONE, POINTS_FREE, SitterEvent, SitterOrder, SitterSettings, sitter_ranking

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def sitting_on(db):
    settings = SiteSettings.load()
    settings.show_sitting = True
    settings.save()


@pytest.fixture
def owner(make_user):
    return make_user("urlauber", "member")


@pytest.fixture
def sitter(make_user):
    user = make_user("helfer", "member")
    SitterSettings.objects.create(user=user, rules_accepted_at=timezone.now())
    return user


def _order(owner, **kwargs):
    defaults = {
        "kind": SitterOrder.Kind.OTHER,
        "task": "Bauschleife füllen",
        "due": timezone.now() - timedelta(minutes=5),
    }
    return SitterOrder.objects.create(owner=owner, created_by=owner, **{**defaults, **kwargs})


def test_create_own_order(member_client, member):
    due = (timezone.localtime() + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
    response = member_client.post(
        reverse("sitting_mine"), {"kind": "other", "task": "Werft voll machen", "planet": "3 : 42 : 3", "due": due}
    )
    assert response.status_code == 302
    order = SitterOrder.objects.get()
    assert order.owner == member and order.created_by == member
    assert order.planet == "3:42:3" and not order.is_standing


def test_order_needs_due_time_and_description(member_client):
    response = member_client.post(reverse("sitting_mine"), {"kind": "other"})
    assert response.status_code == 200
    assert not SitterOrder.objects.exists()
    errors = response.context["form"].errors
    assert "task" in errors and "due" in errors


def test_members_cannot_create_standing_orders(member_client, member):
    member_client.post(reverse("sitting_mine"), {"kind": "other", "task": "x", "is_standing": "on"})
    assert not SitterOrder.objects.filter(is_standing=True).exists()


def test_list_splits_due_standing_and_upcoming(client, sitter, owner):
    due = _order(owner)
    soon = _order(owner, due=timezone.now() + timedelta(hours=3))
    _order(owner, due=timezone.now() + timedelta(days=3))
    standing = _order(owner, is_standing=True, due=None)
    client.force_login(sitter)
    context = client.get(reverse("sitting_list")).context
    assert context["due"] == [due]
    assert context["upcoming"] == [soon]
    assert context["standing"] == [standing]
    assert context["later"] == 1
    assert context["may_sit"]


def test_done_closes_order_and_counts_points(client, sitter, owner):
    order = _order(owner)
    client.force_login(sitter)
    client.post(reverse("sitting_order_done", args=[order.pk]), {"text": "Mine gebaut"})
    order.refresh_from_db()
    assert order.done_by == sitter and order.done_at is not None
    event = SitterEvent.objects.get()
    assert (event.sitter, event.owner, event.action, event.text) == (sitter, owner, "done", "Mine gebaut")
    assert sitter_ranking() == [(sitter.pk, 1, 0, POINTS_DONE)]


def test_standing_order_stays_open(client, sitter, owner):
    order = _order(owner, is_standing=True, due=None)
    client.force_login(sitter)
    client.post(reverse("sitting_order_done", args=[order.pk]))
    order.refresh_from_db()
    assert order.done_at is None
    assert SitterEvent.objects.get().action == SitterEvent.Action.FREE
    assert sitter_ranking()[0][3] == POINTS_FREE


def test_sitting_needs_accepted_rules(member_client, owner):
    order = _order(owner)
    response = member_client.post(reverse("sitting_order_done", args=[order.pk]))
    assert response.url == reverse("sitting_settings")
    order.refresh_from_db()
    assert order.done_at is None and not SitterEvent.objects.exists()


def test_free_help_respects_owner_choice(client, sitter, owner):
    SitterSettings.objects.create(user=owner, allow_sitting=False)
    client.force_login(sitter)
    client.post(reverse("sitting_free_help"), {"owner": owner.pk, "text": "Wasser repariert"})
    assert not SitterEvent.objects.exists()


def test_access_note_is_a_placeholder_shown_to_members_not_guests(client, sitter, owner, guest):
    SitterSettings.objects.create(user=owner, access_note="Sitter-Code per Ingame-Nachricht")
    _order(owner)
    client.force_login(sitter)
    assert "Sitter-Code per Ingame-Nachricht" in client.get(reverse("sitting_list")).content.decode()
    client.force_login(guest)
    assert "Sitter-Code per Ingame-Nachricht" not in client.get(reverse("sitting_list")).content.decode()


def test_settings_accept_and_withdraw_rules(member_client, member):
    member_client.post(reverse("sitting_settings"), {"allow_sitting": "on", "access_note": "", "accept_rules": "on"})
    assert SitterSettings.objects.get(user=member).rules_accepted_at is not None
    member_client.post(reverse("sitting_settings"), {"allow_sitting": "on", "access_note": ""})
    assert SitterSettings.objects.get(user=member).rules_accepted_at is None


def test_only_owner_deletes_order(client, sitter, owner):
    order = _order(owner)
    client.force_login(sitter)
    client.post(reverse("sitting_order_delete", args=[order.pk]))
    assert SitterOrder.objects.filter(pk=order.pk).exists()
    client.force_login(owner)
    client.post(reverse("sitting_order_delete", args=[order.pk]))
    assert not SitterOrder.objects.filter(pk=order.pk).exists()


def test_history_shows_own_events(client, sitter, owner, make_user):
    other = make_user("fremd", "member")
    SitterEvent.objects.create(sitter=sitter, owner=owner, action="free", text="sichtbar")
    SitterEvent.objects.create(sitter=other, owner=other, action="free", text="fremder Eintrag")
    client.force_login(owner)
    html = client.get(reverse("sitting_history")).content.decode()
    assert "sichtbar" in html and "fremder Eintrag" not in html


def test_navigation_has_sitting(member_client):
    assert reverse("sitting_list") in member_client.get(reverse("home")).content.decode()


def test_hidden_by_default_except_for_admins(member_client, admin_client):
    settings = SiteSettings.load()
    settings.show_sitting = False
    settings.save()
    assert member_client.get(reverse("sitting_list")).status_code == 404
    assert reverse("sitting_list") not in member_client.get(reverse("home")).content.decode()
    response = admin_client.get(reverse("sitting_list"))
    assert response.status_code == 200 and response.context["hidden"]
    assert reverse("sitting_list") in admin_client.get(reverse("home")).content.decode()


def test_admin_can_switch_page_on(admin_client):
    data = {
        f: getattr(SiteSettings.load(), f)
        for f in [
            "parser_history_limit",
            "max_reservations_per_user",
            "reservation_days",
            "max_scan_reservations_per_user",
            "scan_reservation_days",
            "max_offers_per_user",
            "max_orders_per_user",
        ]
    }
    data.update(allow_ingest_manual="on", show_sitting="on")
    admin_client.post(reverse("admin_db_settings"), data)
    assert SiteSettings.load().show_sitting
