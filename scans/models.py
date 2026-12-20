from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone


class Planet(models.Model):
    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    position = models.PositiveSmallIntegerField("Position")
    planet_type = models.CharField("Planetentyp", max_length=50, blank=True)
    object_type = models.CharField("Objekttyp", max_length=50, blank=True)
    latest_geoscan = models.ForeignKey("GeoScan", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Planet"
        verbose_name_plural = "Planeten"
        ordering = ["galaxy", "system", "position"]
        constraints = [models.UniqueConstraint(fields=["galaxy", "system", "position"], name="planet_unique_coords")]

    def __str__(self):
        return self.coords

    def get_absolute_url(self):
        return reverse("planet_detail", args=[self.galaxy, self.system, self.position])

    @property
    def coords(self):
        return f"{self.galaxy}:{self.system}:{self.position}"

    def refresh_latest(self):
        self.latest_geoscan = self.geoscans.order_by("-reported_at", "-pk").first()
        if self.latest_geoscan and self.latest_geoscan.planet_type:
            self.planet_type = self.latest_geoscan.planet_type
        self.save(update_fields=["latest_geoscan", "planet_type", "updated_at"])


class GeoScan(models.Model):
    planet = models.ForeignKey(Planet, on_delete=models.CASCADE, related_name="geoscans")
    reported_at = models.DateTimeField("Berichtszeit", db_index=True)
    reported_at_estimated = models.BooleanField(
        "Zeit geschätzt", default=False, help_text="Kein Datum im Bericht gefunden, Einfügezeit verwendet."
    )
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="geoscans"
    )
    paste = models.ForeignKey("ingest.Paste", on_delete=models.CASCADE, related_name="geoscans")

    planet_type = models.CharField("Planetentyp", max_length=50, blank=True)
    object_type = models.CharField("Objekttyp", max_length=50, blank=True)
    life_conditions = models.FloatField("Lebensbedingungen (%)", null=True, blank=True, db_index=True)
    ice_amount = models.BigIntegerField("Eisvorkommen", null=True, blank=True)
    iron_density = models.FloatField("Eisendichte (%)", null=True, blank=True)
    chem_density = models.FloatField("Chemiedichte (%)", null=True, blank=True)
    ice_density = models.FloatField("Eisdichte (%)", null=True, blank=True)
    gravity = models.FloatField("Gravitation", null=True, blank=True)
    has_moon = models.BooleanField("Mond", null=True, blank=True)
    specials = models.CharField("Besonderheiten", max_length=500, blank=True)
    extra = models.JSONField("Weitere Felder", default=dict, blank=True)

    class Meta:
        verbose_name = "Geoscan"
        verbose_name_plural = "Geoscans"
        ordering = ["-reported_at"]
        constraints = [models.UniqueConstraint(fields=["planet", "reported_at"], name="geoscan_unique_planet_time")]

    def __str__(self):
        return f"Geoscan {self.planet.coords} vom {self.reported_at:%d.%m.%Y %H:%M}"


class ScanReservationQuerySet(models.QuerySet):
    def active(self):
        return self.filter(expires_at__gt=timezone.now())


class ScanReservation(models.Model):
    """A member reserves an unscanned planet for a geo-scan."""

    planet = models.OneToOneField(Planet, on_delete=models.CASCADE, related_name="scan_reservation")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="scan_reservations",
        verbose_name="Reserviert von",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField("Gültig bis", db_index=True)

    objects = ScanReservationQuerySet.as_manager()

    class Meta:
        verbose_name = "Scan-Reservierung"
        verbose_name_plural = "Scan-Reservierungen"
        ordering = ["expires_at", "planet__galaxy", "planet__system", "planet__position"]

    def __str__(self):
        return f"Scan-Reservierung {self.planet.coords} ({self.user})"

    @property
    def is_active(self):
        return self.expires_at > timezone.now()


class FilterPreset(models.Model):
    """A member's saved filter for the scan list, stored as a normalized query string."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="scan_presets")
    name = models.CharField("Name", max_length=50)
    query = models.CharField("Filter", max_length=500, blank=True)
    is_default = models.BooleanField(
        "Standard", default=False, help_text="Wird geladen, wenn die Scanliste ohne Filter geöffnet wird."
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Filtervorlage"
        verbose_name_plural = "Filtervorlagen"
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["user", "name"], name="filterpreset_unique_name")]

    def __str__(self):
        return f"{self.name} ({self.user})"
