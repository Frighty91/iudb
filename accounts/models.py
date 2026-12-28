import hashlib
import logging
import secrets
from datetime import timedelta

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone

from core.logfmt import logfmt
from core.net import client_ip

audit_log = logging.getLogger("iudb.audit")


class Role(models.Model):
    """Dynamic permission role (Admin + 5 customizable roles)."""

    name = models.CharField("Rollenname", max_length=50)
    is_admin = models.BooleanField(default=False, editable=False)
    sort_order = models.PositiveSmallIntegerField(default=0)

    # Rechteverwaltung
    can_ingest = models.BooleanField("Zugriff auf „Einfügen“", default=False)
    can_offers = models.BooleanField("Zugriff auf Angebote", default=False)
    can_orders = models.BooleanField("Zugriff auf Bestellungen", default=False)
    can_invite = models.BooleanField("Mitglieder einladen", default=False)
    can_delete_parses = models.BooleanField("Löschen von Parsereinträgen", default=False)
    can_manage_absences = models.BooleanField("Abwesenheiten pflegen", default=False)

    # Administration Untermenüs
    can_view_admin_history = models.BooleanField("Admin: Parserhistorie", default=False)
    can_view_admin_roles = models.BooleanField("Admin: Rechteverwaltung", default=False)
    can_view_admin_settings = models.BooleanField("Admin: Grundeinstellungen DB", default=False)
    can_view_admin_placeholder1 = models.BooleanField("Admin: Profile und Auswahlmöglichkeiten", default=False)
    can_view_admin_placeholder2 = models.BooleanField("Admin: Rankingauswertung", default=False)

    # Mitglieder bearbeiten (einzelne Felder)
    can_edit_member_name = models.BooleanField("Mitglied bearbeiten: Name", default=False)
    can_edit_member_role = models.BooleanField("Mitglied bearbeiten: Rolle", default=False)
    can_edit_member_rank = models.BooleanField("Mitglied bearbeiten: Rang im Spiel", default=False)
    can_edit_member_playstyle = models.BooleanField(
        "Mitglied bearbeiten: Spielstil, Zugeordneter Fleeter und Staatsform", default=False
    )
    can_edit_member_active = models.BooleanField("Mitglied bearbeiten: Konto aktiv", default=False)
    can_edit_member_homeplanet = models.BooleanField("Mitglied bearbeiten: Heimatplanet und Sichtweite", default=False)

    # Planer
    can_use_start_planner = models.BooleanField("Zielplaner nutzen", default=False)

    # Krieg
    can_war = models.BooleanField("Kriegsfunktionen", default=False)

    # Grundrecht
    can_see_economy = models.BooleanField("Darf Wirtschaft/Produktion sehen", default=True)

    ALL_PERM_FIELDS = [
        "can_ingest",
        "can_offers",
        "can_orders",
        "can_invite",
        "can_delete_parses",
        "can_manage_absences",
        "can_view_admin_history",
        "can_view_admin_roles",
        "can_view_admin_settings",
        "can_view_admin_placeholder1",
        "can_view_admin_placeholder2",
        "can_edit_member_name",
        "can_edit_member_role",
        "can_edit_member_rank",
        "can_edit_member_playstyle",
        "can_edit_member_active",
        "can_edit_member_homeplanet",
        "can_use_start_planner",
        "can_war",
        "can_see_economy",
    ]

    class Meta:
        verbose_name = "Rolle"
        verbose_name_plural = "Rollen"
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self.is_admin:
            for field in self.ALL_PERM_FIELDS:
                setattr(self, field, True)
        super().save(*args, **kwargs)


class User(AbstractUser):
    """Alliance member. The username is the in-game name."""

    class PlayStyle(models.TextChoices):
        BUDDLER = "buddler", "Buddler"
        FLEETER = "fleeter", "Fleeter"
        FORSCHER = "forscher", "Forscher"
        HAENDLER = "haendler", "Händler"
        MONARCH = "monarch", "Monarch"
        WANDLER = "wandler", "Wandler"
        CHEMIEBUDDLER = "chemiebuddler", "Chemie-Buddler"
        EISENBUDDLER = "eisenbuddler", "Eisen-Buddler"
        EISWASSERBUDDLER = "eiswasserbuddler", "Eis-Wasser-Buddler"

    roles = models.ManyToManyField(Role, verbose_name="Rollen", blank=True, related_name="users")

    game_rank = models.CharField(
        "Rang im Spiel",
        max_length=20,
        blank=True,
        help_text="Nur Info für den Stand in der Allianz.",
    )
    game_rank_color = models.CharField(
        "Hintergrundfarbe (Rang)",
        max_length=7,
        blank=True,
        default="",
        help_text="Hex-Farbcode für Rang-Badge, z. B. #2563eb.",
    )
    game_rank_updated_at = models.DateTimeField(null=True, blank=True, editable=False)
    home_planet = models.CharField("Heimatplanet", max_length=20, blank=True, help_text="Koordinaten, z. B. 3:42:3")
    # like the visibility (user, 2026-12-27): taken from pasted pages unless entered by hand
    home_planet_auto = models.BooleanField("Heimatplanet automatisch", default=True)
    # last thing the member did in iudb (pasted a page, put up an offer, placed an order, ...): accounts/activity.py
    last_activity_at = models.DateTimeField("Zuletzt aktiv", null=True, blank=True, editable=False)
    auto_home_planet = models.CharField("Automatisch erkannter Heimatplanet", max_length=20, blank=True, default="")
    play_style = models.CharField(
        "Spielstil",
        max_length=30,
        blank=True,
        help_text="Wird in der Mitgliederliste angezeigt.",
    )
    assigned_fleeter = models.ForeignKey(
        "self",
        verbose_name="Zugeordneter Fleeter",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_members",
        help_text="Wird in der Mitgliederliste neben dem Spielstil angezeigt.",
    )
    government = models.CharField(
        "Staatsform",
        max_length=30,
        blank=True,
        default="",
        help_text="Wird in der Mitgliederliste angezeigt.",
    )
    gravity_min = models.FloatField(
        "Gravitation ab", null=True, blank=True, help_text="Kleinste Gravitation, die du besiedeln kannst, z. B. 0,8"
    )
    gravity_max = models.FloatField(
        "Gravitation bis", null=True, blank=True, help_text="Größte Gravitation, die du besiedeln kannst, z. B. 1,6"
    )
    notes = models.TextField("Notizen (nur für Admins)", blank=True)
    visibility_range = models.CharField(
        "Sichtweite",
        max_length=120,
        blank=True,
        default="",
        help_text="Sichtbereich im Universum, z. B. 3:84 bis 3:110 (wird bei Angeboten und Mitgliedern angezeigt).",
    )
    auto_visibility = models.BooleanField(
        "Automatische Sichtweite",
        default=True,
        help_text="Berechnet die Sichtweite automatisch aus eigenen Planeten und Sichtweite-Gebäuden.",
    )
    auto_visibility_range = models.CharField(
        "Automatisch berechnete Sichtweite",
        max_length=120,
        blank=True,
        default="",
    )

    REQUIRED_FIELDS = []

    @property
    def effective_visibility_range(self) -> str:
        if self.auto_visibility:
            return self.auto_visibility_range or self.visibility_range
        return self.visibility_range

    @property
    def has_gravity_range(self) -> bool:
        return self.gravity_min is not None or self.gravity_max is not None

    class Meta:
        verbose_name = "Mitglied"
        verbose_name_plural = "Mitglieder"
        ordering = ["username"]

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_superuser:
            admin_role = Role.objects.filter(is_admin=True).first()
            if admin_role and not self.roles.filter(pk=admin_role.pk).exists():
                self.roles.add(admin_role)
        should_be_staff = self.is_superuser or self.roles.filter(is_admin=True).exists()
        if self.is_staff != should_be_staff:
            User.objects.filter(pk=self.pk).update(is_staff=should_be_staff)

    def refresh_from_db(self, *args, **kwargs):
        self.__dict__.pop("_roles_cache", None)
        return super().refresh_from_db(*args, **kwargs)

    def _role_list(self) -> list:
        """The user's roles, loaded once per user object: the menu alone asks about a dozen permissions per page,
        each of which was a database query. Cleared when the roles change (signal in accounts.signals)."""
        cached = getattr(self, "_roles_cache", None)
        if cached is None:
            cached = list(self.roles.all()) if self.pk else []
            self._roles_cache = cached
        return cached

    def _any_role(self, *flags: str) -> bool:
        return any(getattr(role, flag, False) for role in self._role_list() for flag in flags)

    def has_perm_flag(self, flag: str) -> bool:
        if not self.is_active:
            return False
        if self.is_superuser:
            return True
        return self._any_role(flag)

    @property
    def is_alliance_admin(self) -> bool:
        return self.is_active and (self.is_superuser or self._any_role("is_admin"))

    @property
    def can_view_admin_nav(self) -> bool:
        if not self.is_active:
            return False
        if self.is_superuser:
            return True
        return self._any_role(
            "is_admin",
            "can_view_admin_history",
            "can_view_admin_roles",
            "can_view_admin_settings",
            "can_view_admin_placeholder1",
            "can_view_admin_placeholder2",
            "can_war",
        )

    @property
    def can_manage_members(self) -> bool:
        if not self.is_active:
            return False
        if self.is_superuser:
            return True
        return self._any_role(
            "is_admin",
            "can_invite",
            "can_edit_member_name",
            "can_edit_member_role",
            "can_edit_member_rank",
            "can_edit_member_playstyle",
            "can_edit_member_active",
            "can_edit_member_homeplanet",
        )

    def can_edit_member(self, other: "User") -> bool:
        if self.is_alliance_admin:
            return True
        if other.is_alliance_admin:
            return False
        return self._any_role(
            "can_edit_member_name",
            "can_edit_member_role",
            "can_edit_member_rank",
            "can_edit_member_playstyle",
            "can_edit_member_active",
            "can_edit_member_homeplanet",
        )

    def assignable_roles(self):
        """Admins dürfen alle Rollen vergeben. Andere nur Rollen, die weiter links stehen
        (kleinere sort_order) als ihre eigene höchste zugewiesene Rolle."""
        if not self.is_active:
            return Role.objects.none()
        if self.is_alliance_admin:
            return Role.objects.all()
        highest_order = self.roles.filter(is_admin=False).aggregate(max_order=models.Max("sort_order"))["max_order"]
        if highest_order is None:
            return Role.objects.none()
        return Role.objects.filter(is_admin=False, sort_order__lt=highest_order)

    def set_game_rank(self, rank: str, when=None) -> bool:
        rank = (rank or "").strip()[:20]
        self.game_rank_updated_at = when or timezone.now()
        if self.game_rank == rank:
            return False
        self.game_rank = rank
        return True

    @property
    def can_see_economy(self) -> bool:
        if not self.is_active:
            return False
        if self.has_perm_flag("can_see_economy"):
            return True
        from core.models import SiteSettings

        return SiteSettings.load().guests_see_economy

    @property
    def can_submit(self) -> bool:
        return self.has_perm_flag("can_ingest")

    @property
    def can_see_offers(self) -> bool:
        return self.has_perm_flag("can_offers")

    @property
    def can_see_orders(self) -> bool:
        return self.has_perm_flag("can_orders")

    @property
    def can_invite(self) -> bool:
        return self.has_perm_flag("can_invite")

    @property
    def can_manage_absences(self) -> bool:
        return self.has_perm_flag("can_manage_absences")

    @property
    def can_view_admin_history(self) -> bool:
        return self.has_perm_flag("can_view_admin_history")

    @property
    def can_view_admin_roles(self) -> bool:
        return self.has_perm_flag("can_view_admin_roles")

    @property
    def can_view_admin_settings(self) -> bool:
        return self.has_perm_flag("can_view_admin_settings")

    @property
    def can_view_admin_placeholder1(self) -> bool:
        return self.has_perm_flag("can_view_admin_placeholder1")

    @property
    def can_view_admin_placeholder2(self) -> bool:
        return self.has_perm_flag("can_view_admin_placeholder2")

    @property
    def can_use_start_planner(self) -> bool:
        return self.has_perm_flag("can_use_start_planner")

    @property
    def can_war(self) -> bool:
        return self.has_perm_flag("can_war")


class Absence(models.Model):
    """Planned or active absence period for an alliance member."""

    user = models.ForeignKey(User, verbose_name="Mitglied", on_delete=models.CASCADE, related_name="absences")
    start_date = models.DateField("Startdatum")
    end_date = models.DateField("Enddatum")
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Abwesenheit"
        verbose_name_plural = "Abwesenheiten"
        ordering = ["start_date", "end_date", "id"]

    def __str__(self):
        return f"{self.user.username}: {self.start_date:%d.%m.%Y} – {self.end_date:%d.%m.%Y}"


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Invite(models.Model):
    """Invite link. Only the token hash is stored; the link is shown once."""

    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    roles = models.ManyToManyField(Role, verbose_name="Rollen", blank=True)
    note = models.CharField("Für wen / Notiz", max_length=100, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField("Gültig bis")
    used_by = models.OneToOneField(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="invite")
    used_at = models.DateTimeField(null=True, blank=True)
    revoked = models.BooleanField("Widerrufen", default=False)

    class Meta:
        verbose_name = "Einladung"
        verbose_name_plural = "Einladungen"
        ordering = ["-created_at"]

    def __str__(self):
        role_names = ", ".join(r.name for r in self.roles.all()) or "Keine Rolle"
        return f"Einladung {self.note or self.pk} ({role_names})"

    @classmethod
    def create(cls, *, created_by, roles=None, note="", days=7):
        token = secrets.token_urlsafe(32)
        invite = cls.objects.create(
            token_hash=_hash_token(token),
            note=note,
            created_by=created_by,
            expires_at=timezone.now() + timedelta(days=days),
        )
        if roles:
            invite.roles.set(roles)
        return invite, token

    @classmethod
    def find_valid(cls, token):
        invite = cls.objects.filter(token_hash=_hash_token(token)).first()
        if invite and invite.is_valid:
            return invite
        return None

    @property
    def is_valid(self):
        return not self.revoked and self.used_by_id is None and self.expires_at > timezone.now()

    @property
    def status(self):
        if self.used_by_id:
            return "benutzt"
        if self.revoked:
            return "widerrufen"
        if self.expires_at <= timezone.now():
            return "abgelaufen"
        return "offen"


class PasswordResetLink(models.Model):
    """One-time link with which a member sets a new password (user, 2026-12-28), made by an admin. Only the token
    hash is stored; the link is shown once. A new link for the same member ends the older ones."""

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="password_reset_links", verbose_name="Mitglied"
    )
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField("Gültig bis")
    used_at = models.DateTimeField(null=True, blank=True)
    revoked = models.BooleanField("Widerrufen", default=False)

    HOURS = 24

    class Meta:
        verbose_name = "Link zum Zurücksetzen des Passworts"
        verbose_name_plural = "Links zum Zurücksetzen des Passworts"
        ordering = ["-created_at"]

    def __str__(self):
        return f"Passwort-Link für {self.user} ({self.created_at:%d.%m.%Y %H:%M})"

    @classmethod
    def create(cls, *, user, created_by, hours=HOURS):
        cls.objects.filter(user=user, used_at__isnull=True, revoked=False).update(revoked=True)
        token = secrets.token_urlsafe(32)
        link = cls.objects.create(
            user=user,
            token_hash=_hash_token(token),
            created_by=created_by,
            expires_at=timezone.now() + timedelta(hours=hours),
        )
        return link, token

    @classmethod
    def find_valid(cls, token):
        link = cls.objects.select_related("user").filter(token_hash=_hash_token(token)).first()
        return link if link and link.is_valid else None

    @property
    def is_valid(self):
        return not self.revoked and self.used_at is None and self.expires_at > timezone.now() and self.user.is_active


class AuditEvent(models.Model):
    """Who did what and when (invites, roles, pastes, settings)."""

    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    action = models.CharField(max_length=50, db_index=True)
    message = models.CharField(max_length=250)
    ip_address = models.CharField(max_length=45, blank=True)
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Protokolleintrag"
        verbose_name_plural = "Protokoll"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.created_at:%d.%m.%Y %H:%M} {self.action}"

    @classmethod
    def log(cls, request, action, message, data=None, user=None):
        if user is None and request is not None and request.user.is_authenticated:
            user = request.user
        safe_data = {k: str(v) for k, v in (data or {}).items()}
        event = cls.objects.create(
            user=user,
            action=action,
            message=message[:250],
            ip_address=client_ip(request) if request is not None else "",
            data=safe_data,
        )
        log_audit(action, user=user.username if user else "", ip=event.ip_address, msg=event.message)
        return event


def log_audit(action, *, user="", ip="", msg=""):
    """Write one logfmt line per security-relevant event for log collectors."""
    audit_log.info(logfmt("iudb-audit", action=action, user=user, ip=ip, msg=msg))
