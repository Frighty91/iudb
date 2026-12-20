"""Sitting: members ask others to take care of their account while they are away.

Modelled on the sitter area of the old Icewars database (iwdb): sitter orders, standing orders,
a history and sitter points. Unlike iwdb, no game passwords are stored and nothing logs into the
game. IceUniverse has no sitter access yet; ``SitterSettings.access_note`` is a free-text
placeholder for whatever the game will offer (e.g. a sitter link or code shared in-game).
"""

from django.conf import settings
from django.db import models
from django.db.models import Count, Q
from django.utils import timezone

# Points per action, as in iwdb (order done 3, help without an order 1).
POINTS_DONE = 3
POINTS_FREE = 1


class SitterSettings(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sitter_settings")
    allow_sitting = models.BooleanField(
        "Andere dürfen mich sitten",
        default=True,
        help_text="Aus: Andere sehen deinen Sitter-Hinweis nur bei deinen eigenen Sitteraufträgen.",
    )
    access_note = models.CharField(
        "Sitter-Zugang",
        max_length=300,
        blank=True,
        help_text=(
            "Platzhalter, bis IceUniverse einen Sitter-Zugang anbietet: z. B. wie man dich erreicht oder "
            "wo der Zugang im Spiel steht. Keine Passwörter eintragen!"
        ),
    )
    rules_accepted_at = models.DateTimeField("Sitterrichtlinien angenommen", null=True, blank=True)

    class Meta:
        verbose_name = "Sitter-Einstellung"
        verbose_name_plural = "Sitter-Einstellungen"

    def __str__(self):
        return f"Sitten: {self.user}"

    @classmethod
    def for_user(cls, user):
        return cls.objects.get_or_create(user=user)[0]


class SitterOrderQuerySet(models.QuerySet):
    def open(self):
        return self.filter(done_at__isnull=True)


class SitterOrder(models.Model):
    class Kind(models.TextChoices):
        BUILDING = "building", "Gebäude"
        SHIP = "ship", "Schiffe"
        RESEARCH = "research", "Forschung"
        OTHER = "other", "Sonstiges"

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sitter_orders", verbose_name="Für"
    )
    kind = models.CharField("Art", max_length=10, choices=Kind.choices, default=Kind.OTHER)
    item = models.ForeignKey(
        "techtree.TechItem",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Gebäude, Schiff oder Forschung",
    )
    quantity = models.PositiveIntegerField("Anzahl", null=True, blank=True)
    planet = models.CharField("Planet", max_length=20, blank=True, help_text="Koordinaten, z. B. 3:42:3")
    earliest = models.DateTimeField(
        "frühestens", null=True, blank=True, help_text="z. B. wenn die erste Bauschleife endet"
    )
    due = models.DateTimeField("fällig ab", null=True, blank=True, help_text="z. B. wenn die Bauschleife leer ist")
    task = models.TextField("Auftrag", blank=True)
    is_standing = models.BooleanField(
        "Dauerauftrag", default=False, help_text="Gilt längere Zeit, z. B. bei Urlaub oder um Werften voll zu halten."
    )
    created_at = models.DateTimeField("Erstellt", auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    done_at = models.DateTimeField("Erledigt", null=True, blank=True)
    done_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    objects = SitterOrderQuerySet.as_manager()

    class Meta:
        verbose_name = "Sitterauftrag"
        verbose_name_plural = "Sitteraufträge"
        ordering = ["due", "pk"]

    def __str__(self):
        return f"#{self.pk} {self.get_kind_display()} für {self.owner}"

    @property
    def is_due(self) -> bool:
        return self.is_standing or self.due is None or self.due <= timezone.now()

    def can_edit(self, user) -> bool:
        return user.pk == self.owner_id or user.can_manage_members


class SitterEvent(models.Model):
    """History: what a sitter did for whom. Points are derived from these rows."""

    class Action(models.TextChoices):
        DONE = "done", "Auftrag erledigt"
        FREE = "free", "Ohne Auftrag geholfen"
        NOTE = "note", "Notiz"

    sitter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sitter_events", verbose_name="Sitter"
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sat_events", verbose_name="Bei"
    )
    order = models.ForeignKey(
        SitterOrder, on_delete=models.SET_NULL, null=True, blank=True, related_name="events", verbose_name="Auftrag"
    )
    action = models.CharField("Aktion", max_length=10, choices=Action.choices)
    text = models.CharField("Notiz", max_length=500, blank=True)
    created_at = models.DateTimeField("Zeit", auto_now_add=True)

    class Meta:
        verbose_name = "Sitter-Eintrag"
        verbose_name_plural = "Sitterhistorie"
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"{self.sitter} bei {self.owner}: {self.get_action_display()}"

    @property
    def points(self) -> int:
        return {self.Action.DONE: POINTS_DONE, self.Action.FREE: POINTS_FREE}.get(self.action, 0)


def sitter_ranking(since=None):
    """[(user_id, done, free, points)] sorted by points, for all sitters with at least one point."""
    events = SitterEvent.objects.exclude(action=SitterEvent.Action.NOTE)
    if since is not None:
        events = events.filter(created_at__gte=since)
    rows = (
        events.values("sitter")
        .annotate(
            done=Count("pk", filter=Q(action=SitterEvent.Action.DONE)),
            free=Count("pk", filter=Q(action=SitterEvent.Action.FREE)),
        )
        .order_by()
    )
    ranking = [(r["sitter"], r["done"], r["free"], r["done"] * POINTS_DONE + r["free"] * POINTS_FREE) for r in rows]
    return sorted(ranking, key=lambda row: -row[3])
