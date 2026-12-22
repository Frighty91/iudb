"""Orders of resources and ships between alliance members, with partial deliveries."""

from datetime import timedelta

from django.conf import settings
from django.db import models, transaction
from django.db.models import Q, Sum
from django.urls import reverse
from django.utils import timezone

# Resources that cannot be sent to another planet.
NOT_TRANSPORTABLE = {"energie", "bevoelkerung"}


class Order(models.Model):
    """A member asks for resources and/or ships at one of their planets."""

    class Status(models.TextChoices):
        OPEN = "open", "offen"
        DONE = "done", "erledigt"
        CANCELLED = "cancelled", "storniert"

    class Priority(models.IntegerChoices):
        LOW = 0, "niedrig"
        NORMAL = 1, "normal"
        URGENT = 2, "dringend"

    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="orders", verbose_name="Besteller"
    )
    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    position = models.PositiveSmallIntegerField("Position")
    purpose = models.CharField("Zweck", max_length=100, blank=True, help_text="z. B. Ausbau Werft")
    note = models.TextField("Notiz", blank=True)
    priority = models.PositiveSmallIntegerField("Priorität", choices=Priority.choices, default=Priority.NORMAL)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    is_recurring = models.BooleanField("Wiederkehrend", default=False)
    interval_days = models.PositiveSmallIntegerField("Intervall (Tage)", null=True, blank=True)
    next_run_at = models.DateTimeField("Nächste Erstellung", null=True, blank=True, db_index=True)
    created_at = models.DateTimeField("Erstellt", auto_now_add=True)
    closed_at = models.DateTimeField("Abgeschlossen", null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Leer, wenn die Bestellung durch die letzte Lieferung erledigt wurde.",
    )

    class Meta:
        verbose_name = "Bestellung"
        verbose_name_plural = "Bestellungen"
        ordering = ["-priority", "created_at"]

    def __str__(self):
        return f"#{self.pk} {self.coords} für {self.requester}"

    def get_absolute_url(self):
        return reverse("order_detail", args=[self.pk])

    @property
    def coords(self):
        return f"{self.galaxy}:{self.system}:{self.position}"

    @property
    def is_open(self):
        return self.status == self.Status.OPEN

    def can_close(self, user) -> bool:
        """Nur der eigene Besteller (mit Bestellrecht) oder ein Admin darf schließen/stornieren."""
        return user.is_alliance_admin or (user.can_see_orders and user.pk == self.requester_id)

    def refresh_status(self) -> None:
        """Mark the order done when every line is delivered, and open again when a delivery is
        removed from an order the last delivery had completed. Manual closes stay closed."""
        if self.status == self.Status.CANCELLED:
            return
        complete = all(line.remaining == 0 for line in self.lines.all())
        if self.status == self.Status.OPEN and complete:
            self.status, self.closed_at, self.closed_by = self.Status.DONE, timezone.now(), None
        elif self.status == self.Status.DONE and not complete and self.closed_by_id is None:
            self.status, self.closed_at = self.Status.OPEN, None
        else:
            return
        self.save(update_fields=["status", "closed_at", "closed_by"])

    @classmethod
    def spawn_due_recurring(cls) -> int:
        """Create new open orders for every due recurring order and move the series forward."""
        now = timezone.now()
        due_ids = list(
            cls.objects.filter(
                is_recurring=True,
                interval_days__isnull=False,
                next_run_at__isnull=False,
                next_run_at__lte=now,
            ).values_list("pk", flat=True)
        )
        created = 0
        for pk in due_ids:
            with transaction.atomic():
                template = cls.objects.select_for_update().filter(pk=pk, is_recurring=True).first()
                if template is None or template.next_run_at is None or template.next_run_at > now:
                    continue
                interval = max(template.interval_days or 1, 1)
                delta = timedelta(days=interval)
                next_run = template.next_run_at + delta
                while next_run <= now:
                    next_run += delta

                new_order = cls.objects.create(
                    requester=template.requester,
                    galaxy=template.galaxy,
                    system=template.system,
                    position=template.position,
                    purpose=template.purpose,
                    note=template.note,
                    priority=template.priority,
                    status=cls.Status.OPEN,
                    is_recurring=True,
                    interval_days=interval,
                    next_run_at=next_run,
                )
                for line in template.lines.all():
                    OrderLine.objects.create(
                        order=new_order,
                        resource=line.resource,
                        ship=line.ship,
                        quantity=line.quantity,
                    )
                template.is_recurring = False
                template.interval_days = None
                template.next_run_at = None
                template.save(update_fields=["is_recurring", "interval_days", "next_run_at"])
                created += 1
        return created


class OrderLineQuerySet(models.QuerySet):
    def with_delivered(self):
        return self.annotate(delivered_sum=Sum("deliveries__quantity"))


class OrderLine(models.Model):
    """One resource or ship type with the ordered quantity."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    resource = models.ForeignKey(
        "techtree.Resource", on_delete=models.PROTECT, null=True, blank=True, verbose_name="Ressource"
    )
    ship = models.ForeignKey(
        "techtree.TechItem",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        limit_choices_to={"kind": "ship"},
        verbose_name="Schiff",
    )
    quantity = models.PositiveBigIntegerField("Menge")

    objects = OrderLineQuerySet.as_manager()

    class Meta:
        verbose_name = "Bestellposten"
        verbose_name_plural = "Bestellposten"
        ordering = ["ship", "resource__order", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(resource__isnull=False, ship__isnull=True) | Q(resource__isnull=True, ship__isnull=False),
                name="orderline_resource_xor_ship",
            ),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="orderline_quantity_positive"),
        ]

    def __str__(self):
        return f"{self.quantity} {self.item}"

    @property
    def item(self):
        return self.ship or self.resource

    @property
    def delivered(self) -> int:
        if hasattr(self, "delivered_sum"):
            return self.delivered_sum or 0
        return self.deliveries.aggregate(total=Sum("quantity"))["total"] or 0

    @property
    def remaining(self) -> int:
        return max(self.quantity - self.delivered, 0)

    @property
    def percent(self) -> int:
        return min(100, round(100 * self.delivered / self.quantity)) if self.quantity else 100


class Delivery(models.Model):
    """A member reports that they sent part of an order line."""

    line = models.ForeignKey(OrderLine, on_delete=models.CASCADE, related_name="deliveries")
    supplier = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="deliveries", verbose_name="Lieferant"
    )
    quantity = models.PositiveBigIntegerField("Menge")
    created_at = models.DateTimeField("Gemeldet", auto_now_add=True)
    transfer = models.ForeignKey(
        "Transfer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="deliveries",
        help_text="Gesetzt, wenn die Lieferung aus einem eingefügten Transportbericht stammt.",
    )

    class Meta:
        verbose_name = "Lieferung"
        verbose_name_plural = "Lieferungen"
        ordering = ["-created_at", "-pk"]
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="delivery_quantity_positive")]

    def __str__(self):
        return f"{self.quantity} {self.line.item} von {self.supplier}"

    def can_delete(self, user) -> bool:
        return user.is_alliance_admin or (user.can_see_orders and user.pk == self.supplier_id)


class Transfer(models.Model):
    """A transport between two players, from a pasted transport report.

    Sender and receiver may both paste their report; the key fields keep one record.
    """

    sent_at = models.DateTimeField("Zeit", db_index=True)
    sender_name = models.CharField("Absender", max_length=100)
    receiver_name = models.CharField("Empfänger", max_length=100)
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="transfers_sent"
    )
    receiver = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="transfers_received"
    )
    start = models.CharField("Start", max_length=20)
    target = models.CharField("Ziel", max_length=20)
    status_text = models.CharField("Status", max_length=100, blank=True)
    paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    matched_at = models.DateTimeField(
        null=True, blank=True, help_text="Wann der Transport mit offenen Bestellungen abgeglichen wurde."
    )

    class Meta:
        verbose_name = "Transfer"
        verbose_name_plural = "Transfers"
        ordering = ["-sent_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["sent_at", "sender_name", "receiver_name", "start", "target"], name="transfer_unique_report"
            )
        ]

    def __str__(self):
        return f"{self.sender_name} → {self.receiver_name} ({self.sent_at:%d.%m.%Y %H:%M})"


class TransferItem(models.Model):
    transfer = models.ForeignKey(Transfer, on_delete=models.CASCADE, related_name="items")
    resource = models.ForeignKey("techtree.Resource", on_delete=models.PROTECT, verbose_name="Ressource")
    delivered = models.PositiveBigIntegerField("Übergeben", default=0)
    expired = models.PositiveBigIntegerField("Verfallen", default=0)
    returned = models.PositiveBigIntegerField("Rückfracht", default=0)

    class Meta:
        verbose_name = "Transferposten"
        verbose_name_plural = "Transferposten"
        ordering = ["resource__order"]
        constraints = [models.UniqueConstraint(fields=["transfer", "resource"], name="transferitem_unique_resource")]

    def __str__(self):
        return f"{self.delivered} {self.resource}"


class TransferShip(models.Model):
    """Ships handed over in a ship transfer report ("Schiffsübergabebericht")."""

    transfer = models.ForeignKey(Transfer, on_delete=models.CASCADE, related_name="ships")
    ship_name = models.CharField("Schiffstyp", max_length=150)
    ship = models.ForeignKey(
        "techtree.TechItem",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Schiff",
        help_text="Das Schiff aus dem Techtree, falls der Name eindeutig passt.",
    )
    count = models.PositiveIntegerField("Anzahl", default=0)

    class Meta:
        verbose_name = "übergebenes Schiff"
        verbose_name_plural = "übergebene Schiffe"
        ordering = ["ship_name"]
        constraints = [models.UniqueConstraint(fields=["transfer", "ship_name"], name="transfership_unique_name")]

    def __str__(self):
        return f"{self.count} {self.ship_name}"


class RankingShip(models.Model):
    """Admin setting: a ship counts in the transfer ranking with "Schiffsübergabe berücksichtigen"."""

    ship = models.OneToOneField(
        "techtree.TechItem", on_delete=models.CASCADE, related_name="ranking_setting", verbose_name="Schiff"
    )
    included = models.BooleanField("im Ranking berücksichtigen", default=False)
    costs = models.JSONField(
        "Kosten",
        default=dict,
        blank=True,
        help_text="Eigene Kosten je Ressource; fehlende Ressourcen: Kosten aus dem Techtree.",
    )

    class Meta:
        verbose_name = "Schiff im Transfer-Ranking"
        verbose_name_plural = "Schiffe im Transfer-Ranking"

    def __str__(self):
        return str(self.ship)


class TreasuryEntry(models.Model):
    """A booking in the alliance treasury ("Allianzkasse"), from a pasted treasury page.

    Deposits and alliance tax count as credits sent by the payer, payouts as credits
    received by the recipient (see the transfer ranking).
    """

    class Kind(models.TextChoices):
        TAX = "tax", "Allianzsteuer"
        DEPOSIT = "deposit", "Einzahlung"
        PAYOUT = "payout", "Auszahlung"

    kind = models.CharField("Art", max_length=10, choices=Kind.choices)
    booked_at = models.DateTimeField("Zeit", db_index=True)
    actor_name = models.CharField("Spieler", max_length=100, help_text="Einzahler bzw. auszahlender Spieler.")
    recipient_name = models.CharField("Empfänger", max_length=100, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    amount = models.DecimalField("Betrag", max_digits=20, decimal_places=6)
    balance = models.DecimalField("Kassenstand danach", max_digits=20, decimal_places=6, null=True, blank=True)
    paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Buchung der Allianzkasse"
        verbose_name_plural = "Buchungen der Allianzkasse"
        ordering = ["-booked_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["kind", "booked_at", "actor_name", "recipient_name", "amount", "balance"],
                name="treasuryentry_unique_booking",
            )
        ]

    def __str__(self):
        who = f"{self.actor_name} → {self.recipient_name}" if self.recipient_name else self.actor_name
        return f"{self.get_kind_display()} {who} {self.amount} ({self.booked_at:%d.%m.%Y %H:%M})"


class Offer(models.Model):
    """A member offers resources and/or ships to alliance members."""

    class Status(models.TextChoices):
        OPEN = "open", "offen"
        DONE = "done", "abgeschlossen"
        CANCELLED = "cancelled", "storniert"

    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="offers", verbose_name="Anbieter"
    )
    origin = models.CharField("Startplanet", max_length=20, blank=True, help_text="Optional: Koordinaten, z. B. 3:42:3")
    note = models.TextField("Notiz", blank=True)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    created_at = models.DateTimeField("Erstellt", auto_now_add=True)
    closed_at = models.DateTimeField("Abgeschlossen", null=True, blank=True)

    class Meta:
        verbose_name = "Angebot"
        verbose_name_plural = "Angebote"
        ordering = ["-created_at"]

    def __str__(self):
        return f"Angebot #{self.pk} von {self.provider}"

    def get_absolute_url(self):
        return reverse("offer_detail", args=[self.pk])

    @property
    def is_open(self):
        return self.status == self.Status.OPEN

    def can_close(self, user) -> bool:
        return user.is_alliance_admin or (user.can_see_offers and user.pk == self.provider_id)

    def refresh_status(self) -> None:
        if self.status == self.Status.CANCELLED:
            return
        complete = all(line.remaining == 0 for line in self.lines.all())
        if self.status == self.Status.OPEN and complete:
            self.status, self.closed_at = self.Status.DONE, timezone.now()
        elif self.status == self.Status.DONE and not complete:
            self.status, self.closed_at = self.Status.OPEN, None
        else:
            return
        self.save(update_fields=["status", "closed_at"])


class OfferLineQuerySet(models.QuerySet):
    def with_claimed(self):
        return self.annotate(claimed_sum=Sum("claims__quantity"))


class OfferLine(models.Model):
    """One resource or ship type offered with a quantity."""

    offer = models.ForeignKey(Offer, on_delete=models.CASCADE, related_name="lines")
    resource = models.ForeignKey(
        "techtree.Resource", on_delete=models.PROTECT, null=True, blank=True, verbose_name="Ressource"
    )
    ship = models.ForeignKey(
        "techtree.TechItem",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        limit_choices_to={"kind": "ship"},
        verbose_name="Schiff",
    )
    quantity = models.PositiveBigIntegerField("Menge")

    objects = OfferLineQuerySet.as_manager()

    class Meta:
        verbose_name = "Angebotsposten"
        verbose_name_plural = "Angebotsposten"
        ordering = ["ship", "resource__order", "pk"]

    def __str__(self):
        return f"{self.quantity} {self.item}"

    @property
    def item(self):
        return self.ship or self.resource

    @property
    def claimed(self) -> int:
        if hasattr(self, "claimed_sum"):
            return self.claimed_sum or 0
        return self.claims.aggregate(total=Sum("quantity"))["total"] or 0

    @property
    def remaining(self) -> int:
        return max(self.quantity - self.claimed, 0)

    @property
    def percent(self) -> int:
        return min(100, round(100 * self.claimed / self.quantity)) if self.quantity else 100


class OfferClaim(models.Model):
    """A member claims part of an offer and specifies recipient and target planet."""

    line = models.ForeignKey(OfferLine, on_delete=models.CASCADE, related_name="claims")
    claimer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="offer_claims", verbose_name="Angenommen von"
    )
    recipient_name = models.CharField("Empfänger (an wen)", max_length=100)
    target = models.CharField("Zielkoordinaten (wohin)", max_length=20)
    quantity = models.PositiveBigIntegerField("Menge")
    created_at = models.DateTimeField("Angenommen am", auto_now_add=True)

    class Meta:
        verbose_name = "Angebotsannahme"
        verbose_name_plural = "Angebotsannahmen"
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"{self.quantity} {self.line.item} → {self.recipient_name} ({self.target})"

    def can_delete(self, user) -> bool:
        return user.is_alliance_admin or (
            user.can_see_offers and (user.pk == self.claimer_id or user.pk == self.line.offer.provider_id)
        )
