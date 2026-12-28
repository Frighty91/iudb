import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from accounts.models import AuditEvent, Invite
from core.models import SiteSettings

pytestmark = pytest.mark.django_db
User = get_user_model()


def test_login_required_everywhere(client):
    for name in ["home", "scan_list", "tech_list", "member_list", "paste_new"]:
        response = client.get(reverse(name))
        assert response.status_code == 302
        assert reverse("login") in response["Location"]
    assert client.get(reverse("healthz")).status_code == 200
    assert client.get(reverse("login")).status_code == 200


def test_invite_flow(client, admin_client, admin_user):
    response = admin_client.post(reverse("invite_list"), {"note": "Neuling", "role": "member", "days": 3})
    link = response.context["new_link"]
    token = link.rstrip("/").split("/")[-1]
    invite = Invite.objects.get()
    assert invite.token_hash != token  # only the hash is stored in the DB
    client.logout()
    data = {
        "username": "Neuling",
        "home_planet": "2:98:1",
        "password1": "lang-genug-123",
        "password2": "lang-genug-123",
    }
    response = client.post(reverse("register", args=[token]), data)
    assert response.status_code == 302
    user = User.objects.get(username="Neuling")
    assert user.role == "member" and not user.is_staff
    # second use fails
    client.logout()
    data["username"] = "Zweiter"
    assert client.post(reverse("register", args=[token]), data).status_code == 410
    assert AuditEvent.objects.filter(action="account.registered").exists()


def test_revoked_or_expired_invite_invalid(client, admin_user):
    invite, token = Invite.create(created_by=admin_user, days=1)
    invite.revoked = True
    invite.save()
    assert client.get(reverse("register", args=[token])).status_code == 410
    assert client.get(reverse("register", args=["falsch"])).status_code == 410


def test_member_cannot_manage(member_client):
    assert member_client.get(reverse("invite_list")).status_code == 403
    assert member_client.get(reverse("site_settings")).status_code == 403
    assert member_client.get(reverse("audit_log")).status_code == 403


def test_admin_cannot_demote_self_or_last_admin(admin_client, admin_user, member):
    url = reverse("member_edit", args=[admin_user.pk])
    response = admin_client.post(url, {"role": "member", "is_active": "on"})
    assert response.status_code == 200
    admin_user.refresh_from_db()
    assert admin_user.role == "admin"
    response = admin_client.post(reverse("member_edit", args=[member.pk]), {"role": "guest", "is_active": ""})
    assert response.status_code == 302
    member.refresh_from_db()
    assert member.role == "guest" and not member.is_active


def test_lockout_after_failed_logins(client, member):
    for _ in range(5):
        client.post(reverse("login"), {"username": member.username, "password": "falsch"})
    response = client.post(reverse("login"), {"username": member.username, "password": member.raw_password})
    assert response.status_code == 429


def test_successful_login(client, member):
    response = client.post(reverse("login"), {"username": member.username, "password": member.raw_password})
    assert response.status_code == 302
    assert AuditEvent.objects.filter(action="account.login").exists()


SETTINGS_POST = {
    "alliance_name": "Eiskalt",
    "alliance_tag": "EK",
    "game_url": "https://iceuniverse.de",
    "scan_fresh_days": 2,
    "scan_old_days": 10,
    "reservation_days": 14,
}


def test_settings_page(admin_client):
    response = admin_client.post(reverse("site_settings"), SETTINGS_POST)
    assert response.status_code == 302
    assert "EK" in admin_client.get(reverse("home")).content.decode()
    assert SiteSettings.load().alliance_tag == "EK"


def test_play_style_in_profile_and_member_list(member_client, member):
    response = member_client.post(reverse("profile"), {"home_planet": "", "play_style": "haendler"})
    assert response.status_code == 302
    member.refresh_from_db()
    assert member.get_play_style_display() == "Händler"
    body = member_client.get(reverse("member_list")).content.decode()
    assert "Spielstil" in body and 'class="badge style-haendler">Händler<' in body
    member_client.post(reverse("profile"), {"home_planet": "", "play_style": ""})
    member.refresh_from_db()
    assert member.play_style == ""


def test_home_planet_back_to_automatic(member_client, member):
    from django.utils import timezone

    from economy.models import PlanetStatus
    from ingest.models import Paste

    PlanetStatus.objects.create(
        user=member,
        galaxy=3,
        system=15,
        position=8,
        seen_at=timezone.now(),
        is_latest=True,
        paste=Paste.objects.create(raw_text="status", submitted_by=member),
    )
    manual = {"home_auto": "0", "home_gal": 1, "home_sys": 2, "home_pos": 3, "auto_visibility": "1"}
    member_client.post(reverse("profile"), manual)
    member.refresh_from_db()
    assert member.home_planet == "1:2:3" and not member.home_planet_auto
    member_client.post(reverse("profile"), {"home_auto": "1", "auto_visibility": "1"})
    member.refresh_from_db()
    assert member.home_planet_auto and member.home_planet == "3:15:8"


def test_permissions_follow_role_changes_on_the_same_object(member, django_assert_max_num_queries):
    from accounts.models import Role

    admin = Role.objects.get(is_admin=True)
    with django_assert_max_num_queries(1):
        # one query for all permission checks of the menu
        checks = [member.can_view_admin_nav, member.can_submit, member.can_see_offers, member.is_alliance_admin]
    assert len(checks) == 4
    member.roles.add(admin)
    assert member.is_alliance_admin
    member.roles.remove(admin)
    assert not member.is_alliance_admin


def test_profile_choices_are_stored_in_the_settings():
    from accounts.choices_config import load_profile_choices, save_profile_choices

    choices = load_profile_choices()
    choices["ranks"] = [{"label": "Boss", "text_color": "#ffffff", "bg_color": "#000000"}]
    save_profile_choices(None, choices)
    assert [r["label"] for r in load_profile_choices()["ranks"]] == ["Boss"]


def test_last_activity_follows_what_members_do(admin_client, member):
    from datetime import timedelta

    from django.utils import timezone

    from accounts.activity import note_activity
    from ingest.models import Paste
    from logistics.models import Offer

    assert member.last_activity_at is None
    Paste.objects.create(raw_text="status", submitted_by=member)
    member.refresh_from_db()
    first = member.last_activity_at
    assert first is not None
    Offer.objects.create(provider=member)
    member.refresh_from_db()
    assert member.last_activity_at >= first
    # never back in time
    note_activity(member.pk, timezone.now() - timedelta(days=3))
    member.refresh_from_db()
    assert member.last_activity_at >= first
    page = admin_client.get(reverse("member_list")).content.decode()
    assert timezone.localtime(member.last_activity_at).strftime("%d.%m.%y %H:%M") in page


def test_password_link_flow(client, admin_client, admin_user, member):
    from accounts.models import PasswordResetLink

    response = admin_client.post(reverse("member_password_link", args=[member.pk]))
    assert response.status_code == 302
    page = admin_client.get(reverse("member_edit", args=[member.pk]))
    url = page.context["password_link"]["url"]
    token = url.rstrip("/").split("/")[-1]
    assert PasswordResetLink.objects.get().token_hash != token  # only the hash is stored
    # shown once
    assert admin_client.get(reverse("member_edit", args=[member.pk])).context["password_link"] is None
    data = {"new_password1": "ganz-neues-passwort-7", "new_password2": "ganz-neues-passwort-7"}
    assert client.post(reverse("password_reset_link", args=[token]), data).status_code == 302
    member.refresh_from_db()
    assert member.check_password("ganz-neues-passwort-7")
    # used once
    assert client.get(reverse("password_reset_link", args=[token])).status_code == 410
    assert AuditEvent.objects.filter(action="password.link_created").exists()
    assert AuditEvent.objects.filter(action="password.reset").exists()


def test_new_password_link_ends_the_old_one_and_only_admins_make_them(client, admin_user, member, member_client):
    from accounts.models import PasswordResetLink

    _, old = PasswordResetLink.create(user=member, created_by=admin_user)
    _, new = PasswordResetLink.create(user=member, created_by=admin_user)
    assert client.get(reverse("password_reset_link", args=[old])).status_code == 410
    assert client.get(reverse("password_reset_link", args=[new])).status_code == 200
    assert member_client.post(reverse("member_password_link", args=[admin_user.pk])).status_code == 403
