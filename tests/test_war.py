from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import SiteSettings
from scans.models import Planet
from universe.models import Alliance, Occupation, Player
from war.models import EnemyPlayer, FriendPlayer, War, WarSettings

pytestmark = pytest.mark.django_db


def _player(name, alliance=None, coords=(3, 84, 5), points=1000):
    player = Player.objects.create(name=name, alliance=alliance)
    planet = Planet.objects.create(galaxy=coords[0], system=coords[1], position=coords[2])
    Occupation.objects.create(planet=planet, owner=player, points=points, seen_at=timezone.now())
    return player


def _groups(response):
    return {g["key"]: [r["player"].name for r in g["rows"]] for g in response.context["groups"]}


def test_player_overview_groups_by_diplomacy(member_client):
    site = SiteSettings.load()
    site.alliance_tag = "OWN"
    site.save()
    war = Alliance.objects.create(tag="AllyB", status="war")
    nap = Alliance.objects.create(tag="AllyC", status="nap")
    own = Alliance.objects.create(tag="OWN")
    _player("SpielerA", war)
    _player("SpielerB", nap, (3, 90, 1))
    _player("SpielerC", None, (4, 10, 2))
    _player("SpielerD", own, (3, 91, 2))
    enemy = _player("SpielerE", None, (3, 92, 3))
    EnemyPlayer.objects.create(player=enemy)
    page = member_client.get(reverse("player_overview"))
    assert page.status_code == 200
    groups = _groups(page)
    assert groups["war"] == ["SpielerA"] and groups["enemy"] == ["SpielerE"]
    assert groups[""] == ["SpielerC"] and groups["nap"] == ["SpielerB"] and groups["own"] == ["SpielerD"]
    assert [g["key"] for g in page.context["groups"]][:2] == ["war", "enemy"]
    assert "3:84:5" in page.content.decode()
    # search
    assert _groups(member_client.get(reverse("player_overview"), {"q": "spielerb"}))["nap"] == ["SpielerB"]
    assert _groups(member_client.get(reverse("player_overview"), {"q": "spielerb"}))["war"] == []
    # alliance filter: one alliance or without alliance
    assert _groups(member_client.get(reverse("player_overview"), {"allianz": "AllyB"}))["war"] == ["SpielerA"]
    without = _groups(member_client.get(reverse("player_overview"), {"allianz": "-"}))
    assert without[""] == ["SpielerC"] and without["enemy"] == ["SpielerE"] and without["war"] == []


def test_player_overview_visible_only(member, member_client):
    _player("Nah", None, (3, 90, 1))
    _player("Fern", None, (5, 10, 1))
    member.auto_visibility = False
    member.visibility_range = "3:84 bis 3:110"
    member.save()
    groups = _groups(member_client.get(reverse("player_overview"), {"sichtbar": "1"}))
    assert groups[""] == ["Nah"]
    assert sorted(_groups(member_client.get(reverse("player_overview")))[""]) == ["Fern", "Nah"]


def test_player_lists_need_war_right(member_client):
    player = _player("SpielerA")
    assert member_client.get(reverse("player_list_add", args=["feinde"])).status_code == 302  # dialog of the overview
    assert member_client.get(reverse("war_statistics")).status_code == 200
    member_client.post(reverse("player_list_add", args=["feinde"]), {"name": "SpielerA"})
    assert not EnemyPlayer.objects.exists()
    enemy = EnemyPlayer.objects.create(player=player)
    assert member_client.post(reverse("player_list_remove", args=["feinde", enemy.pk])).status_code == 403
    assert member_client.get(reverse("war_settings")).status_code == 403


def test_enemy_and_friend_lists(admin_client):
    _player("SpielerA")
    _player("SpielerB", None, (3, 90, 1))
    admin_client.post(reverse("player_list_add", args=["feinde"]), {"name": "spielera"})
    enemy = EnemyPlayer.objects.get()
    assert enemy.player.name == "SpielerA"
    # only players from the ranking, no free text
    admin_client.post(reverse("player_list_add", args=["feinde"]), {"name": "SpielerNeu"})
    assert not EnemyPlayer.objects.filter(player__name="SpielerNeu").exists()
    # a player is on one list only
    admin_client.post(reverse("player_list_add", args=["freunde"]), {"name": "SpielerA"})
    assert not FriendPlayer.objects.exists()
    admin_client.post(reverse("player_list_add", args=["freunde"]), {"name": "SpielerB"})
    groups = _groups(admin_client.get(reverse("player_overview")))
    assert groups["friend"] == ["SpielerB"] and "SpielerA" in groups["enemy"]
    keys = [g["key"] for g in admin_client.get(reverse("player_overview")).context["groups"]]
    assert keys[:4] == ["war", "enemy", "friend", ""]
    admin_client.post(reverse("player_list_remove", args=["feinde", enemy.pk]))
    assert not EnemyPlayer.objects.filter(pk=enemy.pk).exists()
    assert admin_client.post(reverse("player_list_add", args=["unbekannt"]), {"name": "X"}).status_code == 404
    # the own alliance is neither offered nor accepted
    SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(alliance_tag="OWN")
    _player("SpielerOwn", Alliance.objects.create(tag="OWN"), (3, 95, 1))
    names = [row[0] for row in admin_client.get(reverse("player_overview")).context["player_names"]]
    assert "SpielerOwn" not in names
    admin_client.post(reverse("player_list_add", args=["freunde"]), {"name": "SpielerOwn"})
    assert not FriendPlayer.objects.filter(player__name="SpielerOwn").exists()


def test_war_settings(admin_client):
    page = admin_client.get(reverse("war_settings"))
    assert page.status_code == 200
    admin_client.post(reverse("war_settings"), {"spy_green_hours": "6", "spy_yellow_hours": "30"})
    settings = WarSettings.load()
    assert (settings.spy_green_hours, settings.spy_yellow_hours) == (6, 30)
    bad = admin_client.post(reverse("war_settings"), {"spy_green_hours": "10", "spy_yellow_hours": "2"})
    assert bad.status_code == 200 and WarSettings.load().spy_yellow_hours == 30


def test_war_badge_in_menu(member_client):
    page = member_client.get(reverse("player_overview")).content.decode()
    assert "war-badge" not in page
    Alliance.objects.create(tag="AllyB", status="war")
    page = member_client.get(reverse("player_overview")).content.decode()
    assert 'class="war-badge">Krieg<' in page


def test_wars_follow_diplomacy(admin_client):
    SiteSettings.objects.update_or_create(pk=SiteSettings.load().pk, defaults={"alliance_tag": "JKA"})
    since = timezone.now() - timedelta(days=3)
    alliance = Alliance.objects.create(tag="TA")
    alliance.status, alliance.status_since = "war", since
    alliance.save()
    war = War.objects.get()
    assert war.started_at == since and war.ended_at is None
    assert war.label("JKA").endswith("– offen") and war.label("JKA").startswith("JKA ⇄ TA")
    alliance.save()  # still at war: no second war
    assert War.objects.count() == 1
    stats = admin_client.get(reverse("war_statistics"), {"krieg": war.pk})
    assert stats.context["selected"] == war and "Gesamtstatistik" in stats.content.decode()
    admin_client.post(
        reverse("war_settings"),
        {"war": war.pk, "direction": "out", "started_at": "2026-12-20T10:00", "ended_at": ""},
    )
    war.refresh_from_db()
    assert war.direction == "out" and war.label("JKA").startswith("JKA ➜ TA · 20.12.2026")
    alliance.status, alliance.status_updated_at = "", timezone.now()
    alliance.save()
    war.refresh_from_db()
    assert war.ended_at is not None and not war.label("JKA").endswith("offen")
