"""War functions: the player overview by diplomacy, players marked as enemies, war settings."""

from django.conf import settings
from django.db import models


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
