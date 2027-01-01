from django import forms

from ingest.parsers.util import parse_coords
from techtree.models import Resource
from techtree.ships import group_by_ship_type, offered_ships

from .models import Order


def orderable_resources():
    Resource.for_name("Energie")
    return Resource.objects.filter(key__in={"eisen", "stahl", "vv4a", "chemie", "eis", "wasser", "credits", "energie"})


def orderable_ships():
    """Ships with a prototype in the research overview (techtree/ships.py)."""
    return offered_ships()


def _resource_label(resource):
    return resource.name or (
        "Energie" if resource.key.lower() in {"x", "energy", "energie"} else resource.key.capitalize()
    )


class ItemQuantitiesMixin:
    """One quantity field per orderable resource and ship; ``items()`` returns (resource, ship, quantity)."""

    def _add_item_fields(self, field_for):
        """``field_for(label, resource_id, ship_id)`` builds the quantity field."""
        self.resource_fields = []
        self.ship_fields = []
        for resource in orderable_resources():
            name = f"res_{resource.pk}"
            self.fields[name] = field_for(_resource_label(resource), resource.pk, None)
            self.resource_fields.append((name, resource))
        for ship in orderable_ships():
            name = f"ship_{ship.pk}"
            self.fields[name] = field_for(ship.name, None, ship.pk)
            self.ship_fields.append((name, ship))

    def clean(self):
        cleaned = super().clean()
        if not self.items():
            raise forms.ValidationError("Bitte mindestens eine Menge angeben.")
        return cleaned

    def items(self):
        result = []
        for name, resource in self.resource_fields:
            if self.cleaned_data.get(name):
                result.append((resource, None, self.cleaned_data[name]))
        for name, ship in self.ship_fields:
            if self.cleaned_data.get(name):
                result.append((None, ship, self.cleaned_data[name]))
        return result

    def bound_resource_fields(self):
        return [self[name] for name, _ in self.resource_fields]

    def bound_ship_fields(self):
        return [self[name] for name, _ in self.ship_fields]

    def ship_field_groups(self):
        """[(group, [bound fields])], e.g. "Transporter Klasse 1", "Kriegsschiffe" (techtree/ships.py)."""
        grouped = group_by_ship_type(self.ship_fields, name=lambda entry: entry[1].name)
        return [(label, [self[name] for name, _ in entries]) for label, entries in grouped]


class LineQuantitiesMixin:
    """One quantity field per line with something left; ``items()`` returns (line, quantity)."""

    empty_message = "Bitte mindestens eine Menge angeben."

    def _add_line_fields(self, lines):
        self.lines = [line for line in lines if line.remaining > 0]
        for line in self.lines:
            self.fields[f"line_{line.pk}"] = forms.IntegerField(
                label=str(line.item), min_value=0, max_value=line.remaining, required=False
            )

    def clean(self):
        cleaned = super().clean()
        if not self.errors and not self.items():
            raise forms.ValidationError(self.empty_message)
        return cleaned

    def items(self):
        return [
            (line, self.cleaned_data[f"line_{line.pk}"])
            for line in self.lines
            if self.cleaned_data.get(f"line_{line.pk}")
        ]

    def rows(self):
        return [(line, self[f"line_{line.pk}"]) for line in self.lines]


def _coords_text(raw: str, message: str = "Bitte Koordinaten wie 3:42:3 angeben.") -> str:
    coords = parse_coords(raw)
    if coords is None:
        raise forms.ValidationError(message)
    return "{}:{}:{}".format(*coords)


class OrderForm(ItemQuantitiesMixin, forms.Form):
    # own planets to pick from (user, 2027-01-01); other coordinates still possible below
    planet = forms.ChoiceField(label="Zielplanet", required=False)
    target = forms.CharField(
        label="oder andere Koordinaten",
        max_length=20,
        required=False,
        help_text="z. B. 3:42:3; nur nötig, wenn der Planet oben nicht in der Liste steht",
    )
    priority = forms.TypedChoiceField(
        label="Priorität", choices=Order.Priority.choices, coerce=int, initial=Order.Priority.NORMAL
    )
    purpose = forms.CharField(label="Zweck", max_length=100, required=False, help_text="z. B. Ausbau Werft")
    note = forms.CharField(label="Notiz", required=False, widget=forms.Textarea(attrs={"rows": 3}))
    is_recurring = forms.BooleanField(label="Wiederkehrende Bestellung", required=False)
    interval_days = forms.IntegerField(
        label="Intervall (in Tagen)",
        min_value=1,
        max_value=365,
        required=False,
        initial=7,
        help_text="Wird nach Ablauf automatisch neu als offene Bestellung angelegt (z. B. 7 = wöchentlich).",
    )

    def __init__(self, *args, lines=(), planets=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["planet"].choices = [*planets, ("", "anderer Planet (Koordinaten unten eingeben)")]
        existing = {(line.resource_id, line.ship_id): line for line in lines}
        self._add_item_fields(
            lambda label, res_id, ship_id: self._quantity_field(label, existing.get((res_id, ship_id)))
        )

    @staticmethod
    def _quantity_field(label, line):
        if line is None:
            return forms.IntegerField(label=label, min_value=0, required=False)
        delivered = line.delivered
        field = forms.IntegerField(
            label=label, min_value=delivered or 0, required=bool(delivered), initial=line.quantity
        )
        if delivered:
            field.help_text = f"geliefert: {delivered:,}".replace(",", ".")
            field.error_messages["required"] = "Schon teilweise geliefert, kann nicht entfernt werden."
            field.error_messages["min_value"] = "Nicht weniger als schon geliefert (%(limit_value)s)."
        return field

    def clean_target(self):
        raw = (self.cleaned_data.get("target") or "").strip()
        if not raw:
            return None
        coords = parse_coords(raw)
        if coords is None:
            raise forms.ValidationError("Bitte Koordinaten wie 3:42:3 angeben.")
        return coords

    def clean(self):
        cleaned = super().clean()
        # typed coordinates win over the selection; without either the order has no target
        if cleaned.get("target") is None and "target" not in self.errors:
            chosen = parse_coords(cleaned.get("planet") or "")
            if chosen is None:
                self.add_error("target", "Bitte einen Planeten wählen oder Koordinaten wie 3:42:3 angeben.")
            else:
                cleaned["target"] = chosen
        if cleaned.get("is_recurring") and not cleaned.get("interval_days"):
            self.add_error("interval_days", "Bitte einen Intervallzeitraum in Tagen angeben.")
        return cleaned


class DeliveryForm(LineQuantitiesMixin, forms.Form):
    def __init__(self, *args, lines=(), **kwargs):
        super().__init__(*args, **kwargs)
        self._add_line_fields(lines)
        # the order page copies the fixed amounts for the fleet bookmarklet (app.js, initDeliverySteps)
        for line in self.lines:
            self.fields[f"line_{line.pk}"].widget.attrs.update(
                {"data-fleet-name": str(line.item), "data-fleet-kind": "ships" if line.ship_id else "resources"}
            )


STATUS_FILTER = [("open", "offen"), ("done", "erledigt"), ("cancelled", "storniert"), ("all", "alle")]


class OrderFilterForm(forms.Form):
    status = forms.ChoiceField(label="Status", choices=STATUS_FILTER, required=False)
    mine = forms.BooleanField(label="nur meine", required=False)


class OfferForm(ItemQuantitiesMixin, forms.Form):
    # own planets to pick from, like the target of an order (user, 2027-01-01)
    origin_planet = forms.ChoiceField(
        label="Startplanet (optional)",
        required=False,
        help_text="Hilft Empfängern bei der Sichtweiten-Prüfung.",
    )
    origin = forms.CharField(
        label="oder andere Koordinaten",
        max_length=20,
        required=False,
        help_text="z. B. 3:42:3; nur nötig, wenn der Planet oben nicht in der Liste steht",
    )
    note = forms.CharField(label="Notiz", required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, lines=(), planets=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["origin_planet"].choices = [*planets, ("", "keiner / andere Koordinaten unten")]
        existing = {(line.resource_id, line.ship_id): line.quantity for line in lines}
        self._add_item_fields(
            lambda label, res_id, ship_id: forms.IntegerField(
                label=label, min_value=0, required=False, initial=existing.get((res_id, ship_id))
            )
        )

    def clean_origin(self):
        raw = (self.cleaned_data.get("origin") or "").strip()
        return _coords_text(raw, "Bitte Koordinaten wie 3:42:3 angeben oder leer lassen.") if raw else ""

    def clean(self):
        cleaned = super().clean()
        # typed coordinates win over the selection
        if not cleaned.get("origin") and "origin" not in self.errors:
            chosen = cleaned.get("origin_planet") or ""
            cleaned["origin"] = _coords_text(chosen) if chosen else ""
        return cleaned


class OfferClaimForm(LineQuantitiesMixin, forms.Form):
    recipient_name = forms.CharField(label="An wen (Spielername)", max_length=100)
    target_planet = forms.ChoiceField(label="Wohin (eigener Planet)", required=False)
    target = forms.CharField(
        label="oder andere Zielkoordinaten",
        max_length=20,
        required=False,
        help_text="z. B. 3:42:3; für einen Planeten außerhalb der Liste, etwa eines anderen Spielers",
    )
    empty_message = "Bitte mindestens eine Menge zum Annehmen angeben."

    def __init__(self, *args, lines=(), planets=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["target_planet"].choices = [*planets, ("", "anderer Planet (Koordinaten unten eingeben)")]
        self._add_line_fields(lines)

    def clean_target(self):
        raw = (self.cleaned_data.get("target") or "").strip()
        return _coords_text(raw) if raw else ""

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("target") and "target" not in self.errors:
            chosen = cleaned.get("target_planet") or ""
            if chosen:
                cleaned["target"] = _coords_text(chosen)
            else:
                self.add_error("target", "Bitte einen Planeten wählen oder Koordinaten wie 3:42:3 angeben.")
        return cleaned
