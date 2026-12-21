from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q

from ingest.parsers.util import parse_coords
from techtree.models import TechItem
from techtree.ships import group_by_ship_type, offered_ship_ids

from .models import SitterOrder, SitterSettings

DATETIME_FORMATS = ["%Y-%m-%dT%H:%M", "%d.%m.%Y %H:%M", "%d.%m.%y %H:%M"]
KIND_ITEMS = {
    SitterOrder.Kind.BUILDING: TechItem.Kind.BUILDING,
    SitterOrder.Kind.SHIP: TechItem.Kind.SHIP,
    SitterOrder.Kind.RESEARCH: TechItem.Kind.RESEARCH,
}


class ItemChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.name} ({obj.get_kind_display()})"


def _grouped_item_choices(queryset):
    """Select groups: Gebäude, Forschung, then ships by type ("Schiffe · Transporter Klasse 1", …)."""
    items = list(queryset)
    choices = [("", "---------")]
    for kind, label in ((TechItem.Kind.BUILDING, "Gebäude"), (TechItem.Kind.RESEARCH, "Forschung")):
        entries = [(item.pk, item.name) for item in items if item.kind == kind]
        if entries:
            choices.append((label, entries))
    ships = [item for item in items if item.kind == TechItem.Kind.SHIP]
    for label, entries in group_by_ship_type(ships):
        choices.append((f"Schiffe · {label}", [(item.pk, item.name) for item in entries]))
    return choices


def _datetime_field(model_field):
    return forms.DateTimeField(
        label=model_field.verbose_name.capitalize(),
        required=False,
        input_formats=DATETIME_FORMATS,
        help_text=model_field.help_text,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
    )


class SitterOrderForm(forms.ModelForm):
    item = ItemChoiceField(
        label="Gebäude, Schiff oder Forschung",
        queryset=TechItem.objects.none(),
        required=False,
        help_text="Aus dem Techtree; sonst im Auftrag beschreiben.",
    )
    earliest = _datetime_field(SitterOrder._meta.get_field("earliest"))
    due = _datetime_field(SitterOrder._meta.get_field("due"))

    class Meta:
        model = SitterOrder
        fields = ["owner", "kind", "item", "quantity", "planet", "earliest", "due", "task", "is_standing"]
        widgets = {"task": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, acting_user, **kwargs):
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user
        # ships only as listed among the prototypes (techtree/ships.py), even if no ship page was pasted
        self.fields["item"].queryset = TechItem.objects.filter(
            Q(kind__in=[TechItem.Kind.BUILDING, TechItem.Kind.RESEARCH], is_placeholder=False)
            | Q(pk__in=offered_ship_ids())
        ).order_by("kind", "name")
        self.fields["item"].choices = _grouped_item_choices(self.fields["item"].queryset)
        if acting_user.can_manage_members:
            self.fields["owner"].queryset = get_user_model().objects.filter(is_active=True).order_by("username")
            self.fields["owner"].required = False
            self.fields["owner"].help_text = "Leer lassen für dich selbst."
        else:
            # standing orders are set up by member managers, as in iwdb
            del self.fields["owner"]
            del self.fields["is_standing"]

    def clean_planet(self):
        raw = (self.cleaned_data.get("planet") or "").strip()
        if not raw:
            return ""
        coords = parse_coords(raw)
        if coords is None:
            raise forms.ValidationError("Bitte Koordinaten wie 3:42:3 angeben oder leer lassen.")
        return "{}:{}:{}".format(*coords)

    def clean(self):
        cleaned = super().clean()
        kind, item = cleaned.get("kind"), cleaned.get("item")
        standing = cleaned.get("is_standing", False)
        if item is not None and KIND_ITEMS.get(kind) != item.kind:
            self.add_error("item", "Passt nicht zur gewählten Art.")
        if item is None and not (cleaned.get("task") or "").strip():
            self.add_error("task", "Bitte beschreiben, was zu tun ist, oder etwas aus dem Techtree wählen.")
        if kind == SitterOrder.Kind.SHIP and not cleaned.get("quantity"):
            self.add_error("quantity", "Wie viele Schiffe?")
        if not standing and cleaned.get("due") is None:
            self.add_error("due", "Ab wann soll der Auftrag erledigt werden?")
        earliest, due = cleaned.get("earliest"), cleaned.get("due")
        if earliest and due and earliest > due:
            self.add_error("earliest", "Darf nicht nach „fällig ab“ liegen.")
        return cleaned

    def save(self, commit=True):
        order = super().save(commit=False)
        if getattr(order, "owner_id", None) is None:
            order.owner = self.acting_user
        if order.pk is None:
            order.created_by = self.acting_user
        if commit:
            order.save()
        return order


class DoneForm(forms.Form):
    text = forms.CharField(label="Notiz für den Auftraggeber", max_length=500, required=False)


class FreeHelpForm(forms.Form):
    owner = forms.ModelChoiceField(label="Bei", queryset=get_user_model().objects.none())
    text = forms.CharField(label="Was hast du gemacht?", max_length=500)

    def __init__(self, *args, acting_user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["owner"].queryset = (
            get_user_model().objects.filter(is_active=True).exclude(pk=acting_user.pk).order_by("username")
        )


class SitterSettingsForm(forms.ModelForm):
    accept_rules = forms.BooleanField(
        label="Ich habe die Sitterrichtlinien gelesen und halte mich daran.", required=False
    )

    class Meta:
        model = SitterSettings
        fields = ["allow_sitting", "access_note"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["accept_rules"].initial = self.instance.rules_accepted_at is not None
