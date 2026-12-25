"""War functions: the player overview by diplomacy, players marked as enemies, wars, war settings."""

from django.conf import settings
from django.db import models
from django.utils import timezone


class EnemyPlayer(models.Model):
    """A player the alliance treats as an enemy, whatever his alliance's diplomacy says."""

    player = models.OneToOneField("universe.Player", on_delete=models.CASCADE, related_name="enemy_mark")
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Feind"
        verbose_name_plural = "Feinde"
        ordering = ["player__name"]

    def __str__(self) -> str:
        return str(self.player)


class FriendPlayer(models.Model):
    """A player the alliance treats as a friend; listed between the enemies and the neutral players."""

    player = models.OneToOneField("universe.Player", on_delete=models.CASCADE, related_name="friend_mark")
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Freund"
        verbose_name_plural = "Freunde"
        ordering = ["player__name"]

    def __str__(self) -> str:
        return str(self.player)


class WarSettings(models.Model):
    """Administration → Krieg (exactly one row): ages for the colour of the last spy report."""

    spy_green_hours = models.PositiveIntegerField(
        "Grün bis (Stunden)", default=5, help_text="Spionagebericht höchstens so alt: grün"
    )
    spy_yellow_hours = models.PositiveIntegerField(
        "Gelb bis (Stunden)", default=24, help_text="Höchstens so alt: gelb; älter: rot"
    )

    class Meta:
        verbose_name = "Kriegseinstellungen"
        verbose_name_plural = "Kriegseinstellungen"

    def __str__(self) -> str:
        return "Kriegseinstellungen"

    @classmethod
    def load(cls) -> "WarSettings":
        obj = cls.objects.order_by("pk").first()
        return obj or cls.objects.create()


class War(models.Model):
    """One war with an alliance: opened when the diplomacy turns to war, closed when it ends. The
    Kriegsstatistiken can be limited to one war (from start to end)."""

    class Direction(models.TextChoices):
        UNKNOWN = "", "unbekannt"
        OUT = "out", "von uns erklärt"
        IN = "in", "gegen uns erklärt"

    alliance = models.ForeignKey("universe.Alliance", on_delete=models.CASCADE, related_name="wars")
    started_at = models.DateTimeField("Beginn")
    ended_at = models.DateTimeField("Ende", null=True, blank=True)
    direction = models.CharField("Kriegserklärung", max_length=3, choices=Direction.choices, blank=True, default="")

    class Meta:
        verbose_name = "Krieg"
        verbose_name_plural = "Kriege"
        ordering = ["-started_at"]

    def __str__(self) -> str:
        return self.label()

    def label(self, own_tag: str = "") -> str:
        """E.g. "JKA ➜ TA · 25.12.2026 – offen"; the arrow points from the side that declared the war."""
        own = own_tag or "Wir"
        if self.direction == self.Direction.OUT:
            sides = f"{own} ➜ {self.alliance.tag}"
        elif self.direction == self.Direction.IN:
            sides = f"{self.alliance.tag} ➜ {own}"
        else:
            sides = f"{own} ⇄ {self.alliance.tag}"
        start = timezone.localtime(self.started_at).strftime("%d.%m.%Y")
        end = timezone.localtime(self.ended_at).strftime("%d.%m.%Y") if self.ended_at else "offen"
        return f"{sides} · {start} – {end}"
