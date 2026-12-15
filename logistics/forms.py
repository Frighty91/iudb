from django import forms

from ingest.parsers.util import parse_coords
from techtree.models import Resource, TechItem

from .models import Order


def orderable_resources():
    Resource.for_name("Energie")
    return Resource.objects.filter(key__in={"eisen", "stahl", "vv4a", "chemie", "eis", "wasser", "credits", "energie"})


def orderable_ships():
    return TechItem.objects.filter(kind=TechItem.Kind.SHIP).order_by("name")


class OrderForm(forms.Form):
    target = forms.CharField(label="Zielplanet", max_length=20, help_text="Koordinaten, z. B. 3:42:3")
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

    def __init__(self, *args, lines=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.resource_fields = []
        self.ship_fields = []
        existing = {(line.resource_id, line.ship_id): line for line in lines}
        for resource in orderable_resources():
            name = f"res_{resource.pk}"
            label = resource.name or ("Energie" if resource.key.lower() in {"x", "energy", "energie"} else resource.key.capitalize())
            self.fields[name] = self._quantity_field(label, existing.get((resource.pk, None)))
            self.resource_fields.append((name, resource))
        for ship in orderable_ships():
            name = f"ship_{ship.pk}"
            self.fields[name] = self._quantity_field(ship.name, existing.get((None, ship.pk)))
            self.ship_fields.append((name, ship))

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
        coords = parse_coords(self.cleaned_data["target"])
        if coords is None:
            raise forms.ValidationError("Bitte Koordinaten wie 3:42:3 angeben.")
        return coords

    def clean(self):
        cleaned = super().clean()
        if not self.items():
            raise forms.ValidationError("Bitte mindestens eine Menge angeben.")
        if cleaned.get("is_recurring") and not cleaned.get("interval_days"):
            self.add_error("interval_days", "Bitte einen Intervallzeitraum in Tagen angeben.")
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


class DeliveryForm(forms.Form):
    def __init__(self, *args, lines=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.lines = [line for line in lines if line.remaining > 0]
        for line in self.lines:
            self.fields[f"line_{line.pk}"] = forms.IntegerField(
                label=str(line.item), min_value=0, max_value=line.remaining, required=False
            )

    def clean(self):
        cleaned = super().clean()
        if not self.errors and not self.items():
            raise forms.ValidationError("Bitte mindestens eine Menge angeben.")
        return cleaned

    def items(self):
        return [
            (line, self.cleaned_data[f"line_{line.pk}"])
            for line in self.lines
            if self.cleaned_data.get(f"line_{line.pk}")
        ]

    def rows(self):
        return [(line, self[f"line_{line.pk}"]) for line in self.lines]


STATUS_FILTER = [("open", "offen"), ("done", "erledigt"), ("cancelled", "storniert"), ("all", "alle")]


class OrderFilterForm(forms.Form):
    status = forms.ChoiceField(label="Status", choices=STATUS_FILTER, required=False)
    mine = forms.BooleanField(label="nur meine", required=False)

class OfferForm(forms.Form):
    origin = forms.CharField(
        label="Startplanet (optional)",
        max_length=20,
        required=False,
        help_text="Koordinaten, z. B. 3:42:3 (hilft Empfängern bei der Sichtweiten-Prüfung).",
    )
    note = forms.CharField(label="Notiz", required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, lines=(), **kwargs):
        super().__init__(*args, **kwargs)
        existing_res = {line.resource_id: line.quantity for line in lines if line.resource_id}
        existing_ship = {line.ship_id: line.quantity for line in lines if line.ship_id}
        self.resource_fields = []
        self.ship_fields = []
        for resource in orderable_resources():
            name = f"res_{resource.pk}"
            label = resource.name or ("Energie" if resource.key.lower() in {"x", "energy", "energie"} else resource.key.capitalize())
            self.fields[name] = forms.IntegerField(
                label=label, min_value=0, required=False, initial=existing_res.get(resource.pk)
            )
            self.resource_fields.append((name, resource))
        for ship in orderable_ships():
            name = f"ship_{ship.pk}"
            self.fields[name] = forms.IntegerField(
                label=ship.name, min_value=0, required=False, initial=existing_ship.get(ship.pk)
            )
            self.ship_fields.append((name, ship))


    def clean_origin(self):
        raw = (self.cleaned_data.get("origin") or "").strip()
        if not raw:
            return ""
        coords = parse_coords(raw)
        if coords is None:
            raise forms.ValidationError("Bitte Koordinaten wie 3:42:3 angeben oder leer lassen.")
        return "{}:{}:{}".format(*coords)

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


class OfferClaimForm(forms.Form):
    recipient_name = forms.CharField(label="An wen (Spielername)", max_length=100)
    target = forms.CharField(label="Wohin (Zielkoordinaten)", max_length=20, help_text="z. B. 3:42:3")

    def __init__(self, *args, lines=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.lines = [line for line in lines if line.remaining > 0]
        for line in self.lines:
            self.fields[f"line_{line.pk}"] = forms.IntegerField(
                label=str(line.item), min_value=0, max_value=line.remaining, required=False
            )

    def clean_target(self):
        coords = parse_coords(self.cleaned_data["target"])
        if coords is None:
            raise forms.ValidationError("Bitte Koordinaten wie 3:42:3 angeben.")
        return "{}:{}:{}".format(*coords)

    def clean(self):
        cleaned = super().clean()
        if not self.errors and not self.items():
            raise forms.ValidationError("Bitte mindestens eine Menge zum Annehmen angeben.")
        return cleaned

    def items(self):
        return [
            (line, self.cleaned_data[f"line_{line.pk}"])
            for line in self.lines
            if self.cleaned_data.get(f"line_{line.pk}")
        ]

    def rows(self):
        return [(line, self[f"line_{line.pk}"]) for line in self.lines]
