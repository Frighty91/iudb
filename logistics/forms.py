from django import forms

from ingest.parsers.util import parse_coords
from techtree.models import Resource, TechItem

from .models import NOT_TRANSPORTABLE, Order

def orderable_resources():
    return (
        Resource.objects.exclude(key__in=NOT_TRANSPORTABLE)
        .exclude(name__istartswith="mengenabhängig")
    )


def orderable_ships():
    return TechItem.objects.filter(kind=TechItem.Kind.SHIP).order_by("name")

class OrderForm(forms.Form):
    """Order header plus one quantity field per transportable resource and per known ship.

    Pass ``lines`` (with delivered quantities) to edit an existing order: a quantity cannot drop
    below what was already delivered, so a line with deliveries cannot be removed.
    """

    target = forms.CharField(label="Zielplanet", max_length=20, help_text="Koordinaten, z. B. 3:42:3")
    priority = forms.TypedChoiceField(
        label="Priorität", choices=Order.Priority.choices, coerce=int, initial=Order.Priority.NORMAL
    )
    purpose = forms.CharField(label="Zweck", max_length=100, required=False, help_text="z. B. Ausbau Werft")
    note = forms.CharField(label="Notiz", required=False, widget=forms.Textarea(attrs={"rows": 3}))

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
        return cleaned

    def items(self):
        """(resource, ship, quantity) for every field with a quantity above zero."""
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
    """One quantity field per order line that still has something open."""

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
