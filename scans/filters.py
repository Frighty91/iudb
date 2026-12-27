import re
from datetime import timedelta
from urllib.parse import urlencode

from django import forms
from django.db.models import Exists, F, OuterRef, Q, Subquery
from django.urls import reverse
from django.utils import timezone

from universe.models import Reservation, SolarSystem

from .models import Planet
from .specials import NEBULA_INFO, SPECIAL_GROUPS, SPECIAL_INFO, clean_special, known_special, special_group

INPUT_STYLE = "font-size: .78rem; margin: 0;"

SORTS = {
    "coords": ["galaxy", "system", "position"],
    "life": [F("latest_geoscan__life_conditions").desc(nulls_last=True)],
    "iron": [F("latest_geoscan__iron_density").desc(nulls_last=True)],
    "chem": [F("latest_geoscan__chem_density").desc(nulls_last=True)],
    "icedens": [F("latest_geoscan__ice_density").desc(nulls_last=True)],
    "gravity": [F("latest_geoscan__gravity").asc(nulls_last=True)],
    "age": [F("latest_geoscan__reported_at").desc()],
    "reserved_by": [F("active_res_user").asc(nulls_last=True)],
    "reserved_until": [F("active_res_expires").asc(nulls_last=True)],
}


class SpecialsField(forms.MultipleChoiceField):
    """Properties to tick (user, 2026-12-27: several at once). Values outside the list stay valid, so old links
    with a typed search text keep working (matched as part of the text)."""

    def valid_value(self, value):
        return isinstance(value, str) and 0 < len(value) <= 50


def special_variants() -> dict[str, set[str]]:
    """Each property (one spelling) with the ways it is written in the latest scans, so ticking "Radioaktiv" also
    finds "Radioktiv". Known properties are always offered (the moon has its own column); written names that only
    add to a known property ("Wasser durch Ureinwohner") are not offered on their own."""
    variants: dict[str, set[str]] = {name: {name} for name in [*SPECIAL_INFO, *NEBULA_INFO] if name != "Mond"}
    texts = Planet.objects.exclude(latest_geoscan__specials="").values_list("latest_geoscan__specials", flat=True)
    for text in texts.distinct():
        for part in (text or "").split(","):
            raw = re.sub(r"\s*\(.*\)\s*$", "", part).strip().lstrip("*•· ").strip()
            name = clean_special(raw)
            if not name or name == "Mond":
                continue
            known = known_special(raw)
            if known and known != name:
                variants.setdefault(known, {known}).add(raw)
                continue
            variants.setdefault(name, {name}).add(raw)
    return dict(sorted(variants.items(), key=lambda item: item[0].casefold()))


class ScanFilterForm(forms.Form):
    galaxy = forms.IntegerField(label="Galaxie", required=False, min_value=0)
    system_from = forms.IntegerField(label="System von", required=False, min_value=0)
    system_to = forms.IntegerField(label="bis", required=False, min_value=0)
    planet_type = forms.ChoiceField(label="Planetentyp", required=False)
    min_life = forms.IntegerField(label="Lebensbed. ab %", required=False, min_value=0)
    min_iron = forms.IntegerField(label="Eisen ab %", required=False, min_value=0)
    min_chem = forms.IntegerField(label="Chemie ab %", required=False, min_value=0)
    min_icedens = forms.IntegerField(label="Eis ab %", required=False, min_value=0)
    grav_from = forms.FloatField(label="Grav. von", required=False, min_value=0)
    grav_to = forms.FloatField(label="Grav. bis", required=False, min_value=0)
    # older links: planets with these properties (all of them)
    special = SpecialsField(label="Besonderheit", required=False, widget=forms.MultipleHiddenInput)
    # the list in the column (user, 2026-12-27): everything ticked; unticked properties hide their planets
    ohne = SpecialsField(label="Ausgeblendete Besonderheiten", required=False, widget=forms.MultipleHiddenInput)
    # "Nur mit Haken": the other way round, only planets with at least one ticked property
    nur = forms.BooleanField(label="Nur mit Haken", required=False, widget=forms.HiddenInput)
    moon = forms.ChoiceField(label="Mond", required=False, choices=[("", "egal"), ("1", "ja"), ("0", "nein")])
    max_age = forms.IntegerField(label="Max. Alter (Tage)", required=False, min_value=1)
    res_user = forms.CharField(label="Name", required=False, max_length=50)
    res_until = forms.CharField(label="Reservierung bis", required=False, max_length=30)
    res_state = forms.ChoiceField(
        label="Funktionen",
        required=False,
        choices=[
            ("", "alle"),
            ("reserved", "reserviert"),
            ("free", "frei"),
            ("mine", "meine"),
        ],
    )
    occupancy = forms.ChoiceField(
        label="Besiedlung",
        required=False,
        choices=[
            ("", "egal"),
            ("free", "nicht besiedelt"),
            ("unreserved", "frei, nicht reserviert"),
            ("taken", "besiedelt"),
        ],
    )
    fits_me = forms.BooleanField(label="für mich besiedelbar", required=False)
    sort = forms.ChoiceField(
        required=False,
        choices=[(key, key) for key in SORTS],
        widget=forms.HiddenInput,
    )
    visible_only = forms.BooleanField(label="Sichtbar", required=False)

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if user is None or not user.has_gravity_range:
            self.fields["fits_me"].disabled = True
            self.fields["fits_me"].widget.attrs["title"] = "Erst im Profil den Gravitationsbereich eintragen."
        types = (
            Planet.objects.exclude(planet_type="")
            .order_by("planet_type")
            .values_list("planet_type", flat=True)
            .distinct()
        )
        self.fields["planet_type"].choices = [("", "alle")] + [(t, t) for t in types]
        self.special_variants = special_variants()
        names = list(self.special_variants)
        hidden = []
        if hasattr(self.data, "getlist"):
            # one spelling: "*Wenig Rohstoffe" from an older link means "Wenig Rohstoffe"
            data = self.data.copy()
            for key in ("special", "ohne"):
                if self.data.getlist(key):
                    data.setlist(key, [v for v in dict.fromkeys(clean_special(x) for x in self.data.getlist(key)) if v])
            self.data = data
            hidden = self.data.getlist("ohne")
        extra = [v for v in hidden if v not in names]
        self.fields["special"].choices = [(n, n) for n in names]
        self.fields["ohne"].choices = [(n, n) for n in names + extra]
        groups = {g: [] for g in SPECIAL_GROUPS}
        for name in names + extra:
            groups[special_group(name)].append((name, name not in hidden))
        self.special_groups = [(g, items) for g, items in groups.items() if items]
        self.special_hidden = hidden
        self.special_only = bool(hasattr(self.data, "get") and self.data.get("nur") in ("1", "on", "true"))
        self.special_shown_count = sum(1 for _, items in self.special_groups for _, shown in items if shown)

        if user is None or not getattr(user, "visibility_range", ""):
            self.fields["visible_only"].disabled = True
            self.fields["visible_only"].widget.attrs["title"] = "Erst im Profil den Sichtbereich eintragen."

        placeholders = {
            "min_life": "ab %",
            "min_iron": "ab %",
            "min_chem": "ab %",
            "min_icedens": "ab %",
            "grav_from": "von",
            "grav_to": "bis",
            "max_age": "Tage",
            "res_user": "Name...",
        }
        narrow_inputs = {
            "res_user": "5.5rem",
        }
        for name, field in self.fields.items():
            field.widget.attrs["form"] = "scan-filter"
            if name != "sort":
                # the list address without the current query: otherwise unticked properties would stay in it
                field.widget.attrs["hx-get"] = reverse("scan_list")
                field.widget.attrs["hx-target"] = "#scan-table"
                field.widget.attrs["hx-include"] = "[form='scan-filter']"
                field.widget.attrs["hx-push-url"] = "true"
                field.widget.attrs["hx-trigger"] = "change, keyup changed delay:800ms"
            if name in placeholders:
                field.widget.attrs["placeholder"] = placeholders[name]
            if isinstance(field.widget, forms.NumberInput):
                field.widget.attrs.setdefault("style", f"width: 3.6rem; padding: .15rem .25rem; {INPUT_STYLE}")
                if name in {"grav_from", "grav_to"}:
                    field.widget.attrs["step"] = "0.01"
                    field.widget.attrs["style"] = f"width: 3.1rem; padding: .15rem .2rem; {INPUT_STYLE}"
            elif isinstance(field.widget, (forms.Select, forms.TextInput)):
                w = narrow_inputs.get(name, "auto")
                field.widget.attrs.setdefault(
                    "style", f"width: {w}; max-width: 6.5rem; padding: .15rem .25rem; {INPUT_STYLE} height: auto;"
                )

    # filters shown in the table header (the "Spaltenfilter" on phones)
    COLUMN_FILTERS = (
        "planet_type",
        "min_iron",
        "min_chem",
        "min_icedens",
        "grav_from",
        "grav_to",
        "min_life",
        "moon",
        "special",
        "ohne",
        "nur",
        "max_age",
        "res_user",
    )

    def column_filter_active(self):
        if not self.is_valid():
            return False
        return any(self.cleaned_data.get(name) not in (None, "", False, []) for name in self.COLUMN_FILTERS)

    def filter(self, queryset):
        active_res = Reservation.objects.active().filter(planet=OuterRef("pk")).order_by("expires_at")
        queryset = queryset.annotate(
            active_res_user=Subquery(active_res.values("user__username")[:1]),
            active_res_expires=Subquery(active_res.values("expires_at")[:1]),
        )
        if not self.is_valid():
            return queryset.order_by(*SORTS["life"], "galaxy", "system", "position")
        data = self.cleaned_data
        if data["galaxy"] is not None:
            queryset = queryset.filter(galaxy=data["galaxy"])
        if data["system_from"] is not None:
            queryset = queryset.filter(system__gte=data["system_from"])
        if data["system_to"] is not None:
            queryset = queryset.filter(system__lte=data["system_to"])
        if data["planet_type"]:
            queryset = queryset.filter(planet_type=data["planet_type"])
        if data["min_life"] is not None:
            queryset = queryset.filter(latest_geoscan__life_conditions__gte=data["min_life"])
        if data["min_iron"] is not None:
            queryset = queryset.filter(latest_geoscan__iron_density__gte=data["min_iron"])
        if data["min_chem"] is not None:
            queryset = queryset.filter(latest_geoscan__chem_density__gte=data["min_chem"])
        if data["min_icedens"] is not None:
            queryset = queryset.filter(latest_geoscan__ice_density__gte=data["min_icedens"])
        if data["grav_from"] is not None or data["grav_to"] is not None:
            queryset = self._filter_gravity(queryset, data["grav_from"], data["grav_to"])
        # every ticked property must be there
        for name in data["special"] or []:
            match = Q()
            for spelling in self.special_variants.get(name, {name}):
                match |= Q(latest_geoscan__specials__icontains=spelling.strip())
            queryset = queryset.filter(match)
        # unticked properties always hide their planets (user, 2026-12-27: also with "Nur mit Haken"); with
        # "Nur mit Haken" a planet also needs at least one ticked property (planets without any drop out)
        hidden_names = set(data["ohne"] or [])
        for name in hidden_names:
            queryset = queryset.exclude(self._special_match(name))
        if data["nur"]:
            match = Q(pk__in=[])
            for name in self.special_variants:
                if name not in hidden_names:
                    match |= self._special_match(name)
            queryset = queryset.filter(match)
        if data["moon"] in ("0", "1"):
            queryset = queryset.filter(latest_geoscan__has_moon=data["moon"] == "1")
        if data["max_age"]:
            since = timezone.now() - timedelta(days=data["max_age"])
            queryset = queryset.filter(latest_geoscan__reported_at__gte=since)
        if data["res_user"]:
            queryset = queryset.filter(
                pk__in=Reservation.objects.active()
                .filter(user__username__icontains=data["res_user"].strip())
                .values("planet_id")
            )
        if data["res_state"] == "reserved":
            queryset = queryset.filter(pk__in=Reservation.objects.active().values("planet_id"))
        elif data["res_state"] == "free":
            queryset = queryset.filter(occupation__owner__isnull=True).exclude(
                pk__in=Reservation.objects.active().values("planet_id")
            )
        elif data["res_state"] == "mine" and self.user is not None and getattr(self.user, "is_authenticated", False):
            queryset = queryset.filter(pk__in=Reservation.objects.active().filter(user=self.user).values("planet_id"))
        queryset = self._filter_occupancy(queryset, data["occupancy"])
        if data["fits_me"] and self.user is not None:
            queryset = self._filter_gravity(queryset, self.user.gravity_min, self.user.gravity_max)
            # planets with an owner cannot be settled (user, 2026-12-27)
            queryset = queryset.filter(occupation__owner__isnull=True)
        if data["visible_only"] and self.user is not None:
            queryset = self._filter_visibility(queryset, self.user.visibility_range)
        order = SORTS.get(data.get("sort") or "life", SORTS["life"])
        return queryset.order_by(*order, "galaxy", "system", "position")

    def _special_match(self, name):
        """Planets with the property in any spelling; a nebula also through the solar system (shown at the type)."""
        match = Q()
        for spelling in self.special_variants.get(name, {name}):
            match |= Q(latest_geoscan__specials__icontains=spelling.strip())
        if name in NEBULA_INFO:
            in_system = Q(center__icontains=name) | Q(feature__icontains=name)
            if name == "Violetter Nebel":
                in_system |= Q(center__icontains="voletter Nebel") | Q(feature__icontains="voletter Nebel")
            match |= Q(
                Exists(SolarSystem.objects.filter(in_system, galaxy=OuterRef("galaxy"), system=OuterRef("system")))
            )
        return match

    @staticmethod
    def _filter_gravity(queryset, low, high):
        if low is None and high is None:
            return queryset
        queryset = queryset.filter(latest_geoscan__gravity__isnull=False)
        if low is not None:
            queryset = queryset.filter(latest_geoscan__gravity__gte=low)
        if high is not None:
            queryset = queryset.filter(latest_geoscan__gravity__lte=high)
        return queryset

    @staticmethod
    def _filter_occupancy(queryset, occupancy):
        if occupancy in {"free", "unreserved"}:
            queryset = queryset.filter(occupation__owner__isnull=True)
        if occupancy == "unreserved":
            queryset = queryset.exclude(pk__in=Reservation.objects.active().values("planet_id"))
        if occupancy == "taken":
            queryset = queryset.filter(occupation__owner__isnull=False)
        return queryset

    @staticmethod
    def _filter_visibility(queryset, raw_range):
        if not raw_range:
            return queryset
        m = re.match(r"^\s*(\d+):(\d+)\s*bis\s*(\d+):(\d+)\s*$", str(raw_range))
        if not m:
            return queryset
        start = (int(m.group(1)), int(m.group(2)))
        end = (int(m.group(3)), int(m.group(4)))
        (g1, s1), (g2, s2) = min(start, end), max(start, end)
        if g1 == g2:
            return queryset.filter(galaxy=g1, system__gte=s1, system__lte=s2)
        return queryset.filter(
            Q(galaxy=g1, system__gte=s1) | Q(galaxy__gt=g1, galaxy__lt=g2) | Q(galaxy=g2, system__lte=s2)
        )


def preset_query(params) -> str:
    pairs = []
    for name in ScanFilterForm.base_fields:
        values = params.getlist(name) if hasattr(params, "getlist") else [params.get(name)]
        for value in values:
            value = (value or "").strip()
            if value:
                pairs.append((name, value))
    return urlencode(pairs)


class PresetForm(forms.Form):
    name = forms.CharField(label="Name", max_length=50)
    is_default = forms.BooleanField(label="als Standard", required=False)
