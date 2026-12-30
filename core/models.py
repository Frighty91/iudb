from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class SiteSettings(models.Model):
    """Installation settings the admin can change at runtime (exactly one row)."""

    alliance_name = models.CharField("Allianzname", max_length=100, default="Meine Allianz")
    alliance_tag = models.CharField("Allianztag", max_length=20, blank=True)
    game_url = models.URLField("Spiel-URL", default="https://iceuniverse.de")

    scan_fresh_days = models.PositiveSmallIntegerField(
        "Scan gilt als frisch bis (Tage)", default=3, validators=[MinValueValidator(1)]
    )
    scan_old_days = models.PositiveSmallIntegerField(
        "Scan gilt als veraltet ab (Tage)",
        default=14,
        validators=[MinValueValidator(1), MaxValueValidator(3650)],
    )
    reservation_days = models.PositiveSmallIntegerField(
        "Planetenreservierung gilt (Tage)",
        default=14,
        validators=[MinValueValidator(1), MaxValueValidator(365)],
        help_text="Danach verfällt eine Reservierung, wenn sie nicht verlängert wird.",
    )
    guests_see_economy = models.BooleanField(
        "Gäste sehen Wirtschaftsdaten",
        default=False,
        help_text="Produktion, Rohstoffbestände und Transfers der Mitglieder auch für Gäste anzeigen.",
    )

    # Grundeinstellungen DB (Untermenü 3)
    parser_history_limit = models.PositiveSmallIntegerField(
        "Anzahl Parsereinträge in Parserhistorie",
        default=50,
        validators=[MinValueValidator(1), MaxValueValidator(1000)],
    )
    max_reservations_per_user = models.PositiveSmallIntegerField(
        "Max. Planetenreservierungen pro Person",
        default=3,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
    )
    max_scan_reservations_per_user = models.PositiveSmallIntegerField(
        "Max. Scan-Reservierungen pro Person",
        default=20,
        validators=[MinValueValidator(1), MaxValueValidator(500)],
    )
    scan_reservation_days = models.PositiveSmallIntegerField(
        "Scan-Reservierung gilt (Tage)",
        default=3,
        validators=[MinValueValidator(1), MaxValueValidator(365)],
        help_text="Danach verfällt eine Scan-Reservierung automatisch, wenn sie nicht erneuert wird.",
    )
    max_offers_per_user = models.PositiveSmallIntegerField(
        "Max. Angebote pro Person",
        default=5,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
    )
    max_orders_per_user = models.PositiveSmallIntegerField(
        "Max. Bestellungen pro Person",
        default=5,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
    )
    allow_ingest_manual = models.BooleanField(
        "Einfügen: Manuelles Textfeld & Datei-Upload erlauben",
        default=True,
        help_text="Erlaubt das klassische Einfügen in ein bearbeitbares Textfeld sowie den JSON-Upload.",
    )
    allow_ingest_clipboard = models.BooleanField(
        "Einfügen: Direktes Auswerten aus Zwischenablage erlauben",
        default=True,
        help_text=(
            "Erlaubt einen 1-Klick-Button, der den Inhalt der Zwischenablage ohne Bearbeitungsfeld direkt auswertet."
        ),
    )
    allow_ingest_bookmarklet = models.BooleanField(
        "Einfügen: Bookmarklets („Aktuelle Seite senden“, "
        "„Planetenübersicht/Gebäude/Forschung/Wirtschaft senden“) erlauben",
        default=True,
        help_text=(
            "Erlaubt ein Browser-Lesezeichen, mit dem Berichte per Klick direkt aus dem Spiel-Tab gesendet werden."
        ),
    )
    show_sitting = models.BooleanField(
        "Seite „Sitten“ anzeigen",
        default=False,
        help_text="Vorbereitung: IceUniverse hat noch kein Sitten. Ausgeblendet sehen nur Admins die Seite.",
    )

    # Allianz → Parserstände (user, 2026-12-29): colour of a date by its age, three steps
    parser_age_color_1 = models.CharField("Parserstände: Farbe Stufe 1", max_length=7, default="#22c55e")
    parser_age_hours_1 = models.PositiveIntegerField(
        "Parserstände: Stufe 1 bis (Stunden)", default=24, validators=[MinValueValidator(1), MaxValueValidator(8760)]
    )
    parser_age_color_2 = models.CharField("Parserstände: Farbe Stufe 2", max_length=7, default="#eab308")
    parser_age_hours_2 = models.PositiveIntegerField(
        "Parserstände: Stufe 2 bis (Stunden)", default=72, validators=[MinValueValidator(1), MaxValueValidator(8760)]
    )
    parser_age_color_3 = models.CharField("Parserstände: Farbe Stufe 3 (älter)", max_length=7, default="#ef4444")

    # Rang im Spiel, Spielstil, Staatsform with colours (Administration → Profile und Auswahlmöglichkeiten); stored
    # here instead of in the audit log, whose old entries the daily cleanup deletes
    profile_choices = models.JSONField("Auswahlmöglichkeiten für Profile", default=dict, blank=True)

    class Meta:
        verbose_name = "Einstellungen"
        verbose_name_plural = "Einstellungen"

    def __str__(self):
        return "Einstellungen"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Round(models.Model):
    """A game round (user, 2026-12-27: the game starts anew from time to time). Exactly one is active; data of the
    others is kept in archives (RoundArchive) and can be brought back at any time."""

    number = models.PositiveIntegerField("Nummer", unique=True)
    name = models.CharField("Name", max_length=100)
    started_at = models.DateTimeField("Begonnen", auto_now_add=True)
    is_active = models.BooleanField("Aktiv", default=False)
    # members need to be let in for this round (user, 2026-12-27); rounds started with the round change do
    approval_required = models.BooleanField("Freischaltung nötig", default=False)

    class Meta:
        verbose_name = "Runde"
        verbose_name_plural = "Runden"
        ordering = ["number"]

    def __str__(self) -> str:
        return f"{self.number}: {self.name}"

    @classmethod
    def active(cls) -> "Round":
        found = cls.objects.filter(is_active=True).first()
        if found is None:
            found, _ = cls.objects.get_or_create(number=1, defaults={"name": "Runde 1", "is_active": True})
            if not found.is_active:
                cls.objects.filter(pk=found.pk).update(is_active=True)
                found.is_active = True
        return found


class RoundArchive(models.Model):
    """The data of one round as it was at a moment (JSON of all round tables, compressed). Written before every
    change of round; never deleted by iudb, so nothing is lost."""

    round = models.ForeignKey(Round, on_delete=models.PROTECT, related_name="archives", verbose_name="Runde")
    created_at = models.DateTimeField("Gesichert", auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="von"
    )
    reason = models.CharField("Anlass", max_length=200, blank=True)
    counts = models.JSONField("Einträge", default=dict, blank=True)
    data = models.TextField("Daten (komprimiert)", editable=False)
    # settings of the round (permissions, profile values, limits, ...) per app, see core/rounds.py
    values = models.JSONField("Einstellungen der Runde", default=dict, blank=True)

    class Meta:
        verbose_name = "Rundensicherung"
        verbose_name_plural = "Rundensicherungen"
        ordering = ["-created_at", "-pk"]

    def __str__(self) -> str:
        return f"{self.round} · {self.created_at:%d.%m.%Y %H:%M}"


class RoundAccess(models.Model):
    """A member let in for a round that needs it (accounts stay; admins always get in)."""

    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="accesses", verbose_name="Runde")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="round_accesses", verbose_name="Mitglied"
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="von"
    )
    approved_at = models.DateTimeField("Freigeschaltet", auto_now_add=True)

    class Meta:
        verbose_name = "Rundenfreischaltung"
        verbose_name_plural = "Rundenfreischaltungen"
        constraints = [models.UniqueConstraint(fields=["round", "user"], name="round_access_unique")]

    def __str__(self) -> str:
        return f"{self.user} → {self.round}"
