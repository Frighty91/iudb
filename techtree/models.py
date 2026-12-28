from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils.text import slugify


def make_slug(name: str) -> str:
    return slugify(name.replace("ß", "ss").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue"))[:120] or "x"


class Resource(models.Model):
    """Resource type. Created automatically while parsing because the alpha may add new ones."""

    key = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=50)
    order = models.PositiveSmallIntegerField(default=100)

    class Meta:
        verbose_name = "Ressource"
        verbose_name_plural = "Ressourcen"
        ordering = ["order", "name"]

    def __str__(self):
        return self.name

    # Known names and spellings -> canonical key and sort order
    ALIASES = {
        "eisen": ("eisen", "Eisen", 10),
        "stahl": ("stahl", "Stahl", 20),
        "vv4a": ("vv4a", "VV4A", 30),
        "chemie": ("chemie", "Chemie", 40),
        "chem. elemente": ("chemie", "Chemie", 40),
        "chemische elemente": ("chemie", "Chemie", 40),
        "eis": ("eis", "Eis", 50),
        "wasser": ("wasser", "Wasser", 60),
        "energie": ("energie", "Energie", 70),
        "credits": ("credits", "Credits", 80),
        "bevölkerung": ("bevoelkerung", "Bevölkerung", 90),
        "arbeitskräfte": ("bevoelkerung", "Bevölkerung", 90),
        "einwohner": ("bevoelkerung", "Bevölkerung", 90),
    }

    @classmethod
    def for_name(cls, raw_name: str) -> "Resource":
        normalized = raw_name.strip().lower()
        key, name, order = cls.ALIASES.get(normalized, (make_slug(raw_name)[:50], raw_name.strip()[:50], 100))
        obj, _ = cls.objects.get_or_create(key=key, defaults={"name": name, "order": order})
        return obj


class TechItem(models.Model):
    class Kind(models.TextChoices):
        RESEARCH = "research", "Forschung"
        BUILDING = "building", "Gebäude"
        SHIP = "ship", "Schiff"
        DEFENSE = "defense", "Verteidigung"
        OTHER = "other", "Sonstiges"

    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=120, unique=True)
    game_id = models.CharField(
        "Spiel-ID",
        max_length=120,
        blank=True,
        db_index=True,
        help_text="Interner Schlüssel des Spiels aus einem API-Import, z. B. kolonie_felsige_planeten.",
    )
    kind = models.CharField("Art", max_length=10, choices=Kind.choices, default=Kind.RESEARCH, db_index=True)
    category = models.CharField("Kategorie", max_length=100, blank=True, db_index=True)
    description = models.TextField("Beschreibung", blank=True)
    fp = models.PositiveIntegerField("Forschungspunkte", null=True, blank=True)
    duration = models.CharField("Dauer", max_length=100, blank=True)
    effects = models.JSONField("Wirkung", default=list, blank=True)
    attributes = models.JSONField(
        "Weitere Angaben", default=dict, blank=True, help_text="z. B. evo, max_level, points, workers, levels"
    )
    is_placeholder = models.BooleanField(
        "Platzhalter",
        default=False,
        help_text="Nur als Voraussetzung bekannt, eigene Seite noch nicht eingefügt.",
    )
    source_paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    first_seen = models.DateTimeField(auto_now_add=True)
    last_confirmed = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Techtree-Eintrag"
        verbose_name_plural = "Techtree"
        ordering = ["kind", "name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("tech_detail", args=[self.slug])

    @staticmethod
    def slug_candidates(name: str, kind: str | None = None) -> list[str]:
        """Slugs an item may have. The game uses some names for a research and a building
        ("Biosphären"); the second one gets the kind as suffix."""
        base = make_slug(name)
        return [base, f"{base[:110]}-{kind}"] if kind else [base]

    @classmethod
    def free_slug(cls, name: str, kind: str | None = None) -> str:
        candidates = cls.slug_candidates(name, kind)
        for slug in candidates:
            if not cls.objects.filter(slug=slug).exists():
                return slug
        number = 2
        while cls.objects.filter(slug=f"{candidates[-1][:110]}-{number}").exists():
            number += 1
        return f"{candidates[-1][:110]}-{number}"

    @classmethod
    def find(cls, name: str, kind: str | None = None, game_id: str = "") -> "TechItem | None":
        """Existing item by game id (if given), otherwise by name.

        An item of another kind only matches if it is a placeholder without game id: its kind
        was a guess (e.g. an unlock without group). A matching name of the same kind wins over a
        differing game id: the game uses aliases ("beste_pornoseiten" in the research list,
        "wo_finde_ich_die_besten_pornoseiten" in the unlocks of a building).
        """
        if game_id:
            by_id = cls.objects.filter(game_id=game_id)
            if kind:
                by_id = by_id.filter(kind=kind)
            item = by_id.order_by("pk").first()
            if item is not None:
                return item
        for slug in cls.slug_candidates(name, kind):
            item = cls.objects.filter(slug=slug).first()
            if item is None:
                continue
            if kind and item.kind != kind and (not item.is_placeholder or item.game_id):
                continue
            return item
        return None

    @classmethod
    def get_or_placeholder(cls, name: str, kind: str | None = None, game_id: str = "") -> "TechItem":
        from .merge import (
            base_name,
            display_name,
            full_name_match,
            named_match,
            provisional_match,
            rename_to_display_name,
        )

        item = cls.find(name, kind, game_id)
        if item is None and (game_id or (name == name.lower() and "(" not in name)):
            # internal name ("systrans" from a game id, "slayer" from "prototypen: slayer" on a research
            # page): the item may already exist under its display name ("Systrans (Systemtransporter
            # Klasse 1)"), or another item (the prototype research) knows the display name
            item = named_match(cls, name, kind)
            if item is None:
                name = display_name(cls, name) or name
                item = cls.find(name, kind, game_id)
        if item is None and base_name(name) != name:
            # display name for an item so far only known by its game id: adopt that placeholder
            item = provisional_match(cls, name, kind)
            if item is not None:
                rename_to_display_name(item, name)
        if item is None:
            # a cut-off name for an item with its own page (user, 2026-12-27)
            item = full_name_match(cls, name, kind)
        if item is None:
            return cls.objects.create(
                name=name[:150],
                slug=cls.free_slug(name, kind),
                kind=kind or cls.Kind.RESEARCH,
                game_id=game_id,
                is_placeholder=True,
            )
        changed = []
        if item.is_placeholder and kind and item.kind != kind:
            item.kind = kind  # e.g. first seen as an unlock without kind, now known as a building
            changed.append("kind")
        if game_id and not item.game_id:
            item.game_id = game_id
            changed.append("game_id")
        if changed:
            item.save(update_fields=changed)
        return item


class Cost(models.Model):
    item = models.ForeignKey(TechItem, on_delete=models.CASCADE, related_name="costs")
    resource = models.ForeignKey(Resource, on_delete=models.PROTECT, related_name="+")
    amount = models.BigIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["item", "resource"], name="cost_unique")]
        ordering = ["resource__order"]

    def __str__(self):
        return f"{self.item}: {self.amount} {self.resource}"


class Requirement(models.Model):
    """``item`` requires ``requires``. ``origin`` is the page that stated it: when that page
    is pasted again, exactly its statements are replaced."""

    item = models.ForeignKey(TechItem, on_delete=models.CASCADE, related_name="requirements")
    requires = models.ForeignKey(TechItem, on_delete=models.CASCADE, related_name="unlocks")
    min_level = models.PositiveSmallIntegerField(null=True, blank=True)
    origin = models.ForeignKey(TechItem, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["item", "requires", "origin"], name="requirement_unique")]

    def __str__(self):
        return f"{self.item} braucht {self.requires}"


class TechItemRevision(models.Model):
    """What a pasted text changed on an item (e.g. after a game patch)."""

    item = models.ForeignKey(TechItem, on_delete=models.CASCADE, related_name="revisions")
    paste = models.ForeignKey("ingest.Paste", on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    changes = models.JSONField(default=dict)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.item} ({self.created_at:%d.%m.%Y})"


class OwnedTech(models.Model):
    """What a member has already researched/built (for the path planner)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="owned_tech")
    item = models.ForeignKey(TechItem, on_delete=models.CASCADE, related_name="+")
    count = models.PositiveIntegerField(
        "Anzahl", null=True, blank=True, help_text="Gebäude: Anzahl auf allen Planeten zusammen (aus dem Gebäude-JSON)."
    )
    counted_at = models.DateTimeField("Anzahl vom", null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "item"], name="ownedtech_unique")]

    def __str__(self):
        return f"{self.user}: {self.item}"


class PlannerState(models.Model):
    """Goal planner values of a member, stored on the server so every device shows the same: the
    settings, ticked steps, the fixed plan and when values were set by hand (browser storage keys and
    their text values). ``player`` is the member the plan is for (an admin may plan for others)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="planner_states")
    player = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    data = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Zielplaner-Stand"
        verbose_name_plural = "Zielplaner-Stände"
        constraints = [models.UniqueConstraint(fields=["user", "player"], name="planner_state_unique")]

    def __str__(self) -> str:
        return f"{self.user} → {self.player}"


class PlannerResult(models.Model):
    """The last computed goal plan for a member's plan (one per version: goal planner and Zielplaner V2), so another
    device shows it without computing again (the plan is computed in the browser). ``key`` identifies the inputs
    (settings, data, planner code); ``data`` is the plan as JSON, compressed."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    player = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    version = models.PositiveSmallIntegerField(default=1)
    key = models.CharField(max_length=64)
    data = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Zielplaner-Ergebnis"
        verbose_name_plural = "Zielplaner-Ergebnisse"
        constraints = [models.UniqueConstraint(fields=["user", "player", "version"], name="planner_result_unique")]

    def __str__(self) -> str:
        return f"{self.user} → {self.player} (V{self.version})"


class SavedPlan(models.Model):
    """A named plan of the flexible goal planner, shared with every member who may use the goal planner (user,
    2026-12-28): a project (settings and own building list), settings only or the list only. Only the owner
    overwrites or deletes it. ``data`` holds what was saved (``rows``, ``between``, ``settings``)."""

    class Kind(models.TextChoices):
        PROJECT = "projekt", "Projekt"
        SETTINGS = "einstellungen", "Einstellungen"
        LIST = "liste", "Bauliste"

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="saved_plans",
        verbose_name="Ersteller",
    )
    title = models.CharField("Titel", max_length=60)
    kind = models.CharField("Art", max_length=20, choices=Kind.choices, default=Kind.PROJECT)
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField("Angelegt", auto_now_add=True)
    updated_at = models.DateTimeField("Gespeichert", auto_now=True)

    class Meta:
        verbose_name = "Gespeicherte Planung"
        verbose_name_plural = "Gespeicherte Planungen"
        ordering = ["-updated_at"]
        constraints = [models.UniqueConstraint(fields=["owner", "title"], name="saved_plan_unique_title")]

    def __str__(self) -> str:
        return f"{self.title} ({self.owner or 'gelöscht'})"


class PlannerCalendar(models.Model):
    """The member's own goal plan as a calendar subscription (Apple Watch, phone calendar): the upcoming
    steps uploaded by the planner page (the plan is computed in the browser) and the secret token of the
    feed address, which calendar apps fetch without logging in."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="planner_calendar")
    token = models.CharField(max_length=64, unique=True)
    events = models.JSONField(default=list, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Zielplaner-Kalender"
        verbose_name_plural = "Zielplaner-Kalender"

    def __str__(self) -> str:
        return str(self.user)
