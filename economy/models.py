"""Resources and production per member and planet, from the sidebar of pasted game pages."""

from django.conf import settings
from django.db import models


class PlanetStatus(models.Model):
    """Snapshot of one planet's status block at the time of a paste.

    ``resources`` maps a resource key (see ``techtree.Resource``) to
    ``{"name", "amount", "per_hour", "storage", "unlimited", "bunker"}``.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="planet_statuses", verbose_name="Mitglied"
    )
    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    position = models.PositiveSmallIntegerField("Position")
    planet_name = models.CharField("Planet", max_length=100, blank=True)
    resources = models.JSONField("Rohstoffe", default=dict)
    satisfaction = models.FloatField("Zufriedenheit (%)", null=True, blank=True)
    fp_per_hour = models.FloatField("Forschungspunkte pro Stunde", null=True, blank=True)
    population_free = models.PositiveIntegerField("Freie Bevölkerung", null=True, blank=True)
    seen_at = models.DateTimeField("Stand", db_index=True)
    is_latest = models.BooleanField(default=False, db_index=True)
    paste = models.OneToOneField("ingest.Paste", on_delete=models.CASCADE, related_name="+")

    class Meta:
        verbose_name = "Planetenstatus"
        verbose_name_plural = "Planetenstatus"
        ordering = ["galaxy", "system", "position", "-seen_at"]
        indexes = [models.Index(fields=["galaxy", "system", "position"])]

    def __str__(self):
        return f"{self.coords} ({self.user}, {self.seen_at:%d.%m.%Y %H:%M})"

    @property
    def coords(self):
        return f"{self.galaxy}:{self.system}:{self.position}"

    @classmethod
    def mark_latest(cls, galaxy, system, position):
        """Flag the newest snapshot of a planet, so lists need no subquery."""
        snapshots = cls.objects.filter(galaxy=galaxy, system=system, position=position)
        newest = snapshots.order_by("-seen_at", "-pk").first()
        snapshots.exclude(pk=getattr(newest, "pk", None)).filter(is_latest=True).update(is_latest=False)
        if newest is not None and not newest.is_latest:
            cls.objects.filter(pk=newest.pk).update(is_latest=True)

    @classmethod
    def research_rate(cls, user) -> float | None:
        """Research points per hour of a member. The sidebar shows the player's global rate (the
        same on every planet), so the newest snapshot counts. None when no rate is known."""
        newest = (
            cls.objects.filter(user=user, fp_per_hour__isnull=False)
            .order_by("-seen_at", "-pk")
            .values_list("fp_per_hour", flat=True)
            .first()
        )
        return newest


class VisionBonus(models.Model):
    """Visibility bonus of a member's planet from its vision buildings (from the buildings page). Stored here
    instead of in the audit log, whose old entries the daily cleanup deletes; belongs to the game round."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="vision_bonuses", verbose_name="Mitglied"
    )
    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    position = models.PositiveSmallIntegerField("Position")
    bonus = models.IntegerField("Sichtweite-Bonus", default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Sichtweite-Bonus"
        verbose_name_plural = "Sichtweite-Boni"
        constraints = [
            models.UniqueConstraint(fields=["user", "galaxy", "system", "position"], name="vision_bonus_unique")
        ]

    def __str__(self) -> str:
        return f"{self.user} {self.galaxy}:{self.system}:{self.position} +{self.bonus}"
