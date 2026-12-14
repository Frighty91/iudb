from datetime import timedelta
from urllib.parse import urlencode

from django import forms
from django.db.models import F, Q
from django.utils import timezone

from core.models import SiteSettings
from universe.models import Reservation

from .models import Planet
from .rating import ICE_PREFIX, score_expression

SORTS = {
    "coords": ["galaxy", "system", "position"],
    "life": [F("latest_geoscan__life_conditions").desc(nulls_last=True)],
    "score": [F("score").desc(nulls_last=True)],
    "ice": [F("latest_geoscan__ice_amount").desc(nulls_last=True)],
    "iron": [F("latest_geoscan__iron_density").desc(nulls_last=True)],
    "chem": [F("latest_geoscan__chem_density").desc(nulls_last=True)],
    "icedens": [F("latest_geoscan__ice_density").desc(nulls_last=True)],
    "gravity": [F("latest_geoscan__gravity").asc(nulls_last=True)],
    "age": [F("latest_geoscan__reported_at").desc()],
}


class ScanFilterForm(forms.Form):
    galaxy = forms.IntegerField(label="Galaxie", required=False, min_value=0)
    system_from = forms.IntegerField(label="System von", required=False, min_value=0)
    system_to = forms.IntegerField(label="bis", required=False, min_value=0)
    planet_type = forms.ChoiceField(label="Planetentyp", required=False)
    min_life = forms.IntegerField(label="Lebensbed. ab %", required=False, min_value=0)
    rating = forms.ChoiceField(
        label="Bewertung",
        required=False,
        choices=[
            ("", "alle"),
            ("very-good", "sehr gut"),
            ("medium", "mittel+"),
            ("weak", "schwach"),
            ("ice", "Eisquelle"),
        ],
    )
    min_score = forms.IntegerField(label="Punkte ab", required=False)
    min_ice = forms.IntegerField(label="Eisvork. ab", required=False, min_value=0)
    min_iron = forms.IntegerField(label="Eisen ab %", required=False, min_value=0)
    min_chem = forms.IntegerField(label="Chemie ab %", required=False, min_value=0)
    min_icedens = forms.IntegerField(label="Eis ab %", required=False, min_value=0)
    grav_from = forms.FloatField(label="Grav. von", required=False, min_value=0)
    grav_to = forms.FloatField(label="Grav. bis", required=False, min_value=0)
    special = forms.CharField(label="Besonderheit", required=False, max_length=50)
    moon = forms.ChoiceField(label="Mond", required=False, choices=[("", "egal"), ("1", "ja"), ("0", "nein")])
    max_age = forms.IntegerField(label="Max. Alter (Tage)", required=False, min_value=1)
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

        placeholders = {
            "min_life": "ab %",
            "min_score": "ab",
            "min_ice": "ab",
            "min_iron": "ab %",
            "min_chem": "ab %",
            "min_icedens": "ab %",
            "grav_from": "von",
            "grav_to": "bis",
            "special": "Suchtext...",
            "max_age": "Tage",
        }
        for name, field in self.fields.items():
            field.widget.attrs["form"] = "scan-filter"
            if name != "sort":
                field.widget.attrs["hx-get"] = ""
                field.widget.attrs["hx-target"] = "#scan-table"
                field.widget.attrs["hx-include"] = "[form='scan-filter']"
                field.widget.attrs["hx-push-url"] = "true"
                field.widget.attrs["hx-trigger"] = "change, keyup changed delay:400ms"
            if name in placeholders:
                field.widget.attrs["placeholder"] = placeholders[name]
            if isinstance(field.widget, forms.NumberInput):
                field.widget.attrs.setdefault("style", "width: 4.5rem; padding: .2rem .35rem; font-size: .8rem; margin: 0;")
                if name in {"grav_from", "grav_to"}:
                    field.widget.attrs["step"] = "0.01"
                    field.widget.attrs["style"] = "width: 3.6rem; padding: .2rem .3rem; font-size: .8rem; margin: 0;"
            elif isinstance(field.widget, (forms.Select, forms.TextInput)):
                field.widget.attrs.setdefault("style", "padding: .2rem .35rem; font-size: .8rem; margin: 0; height: auto;")

    def filter(self, queryset):
        site = SiteSettings.load()
        queryset = queryset.annotate(score=score_expression(site, prefix="latest_geoscan__"))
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
        if data["rating"]:
            queryset = self._filter_rating(queryset, data["rating"], site)
        if data["min_score"] is not None:
            queryset = queryset.filter(score__gte=data["min_score"])
        if data["min_ice"] is not None:
            queryset = queryset.filter(latest_geoscan__ice_amount__gte=data["min_ice"])
        if data["min_iron"] is not None:
            queryset = queryset.filter(latest_geoscan__iron_density__gte=data["min_iron"])
        if data["min_chem"] is not None:
            queryset = queryset.filter(latest_geoscan__chem_density__gte=data["min_chem"])
        if data["min_icedens"] is not None:
            queryset = queryset.filter(latest_geoscan__ice_density__gte=data["min_icedens"])
        if data["grav_from"] is not None or data["grav_to"] is not None:
            queryset = self._filter_gravity(queryset, data["grav_from"], data["grav_to"])
        if data["special"]:
            queryset = queryset.filter(latest_geoscan__specials__icontains=data["special"].strip())
        if data["moon"] in ("0", "1"):
            queryset = queryset.filter(latest_geoscan__has_moon=data["moon"] == "1")
        if data["max_age"]:
            since = timezone.now() - timedelta(days=data["max_age"])
            queryset = queryset.filter(latest_geoscan__reported_at__gte=since)
        queryset = self._filter_occupancy(queryset, data["occupancy"])
        if data["fits_me"] and self.user is not None:
            queryset = self._filter_gravity(queryset, self.user.gravity_min, self.user.gravity_max)
        order = SORTS.get(data.get("sort") or "life", SORTS["life"])
        return queryset.order_by(*order, "galaxy", "system", "position")

    @staticmethod
    def _filter_rating(queryset, rating, site):
        """Same rules as ``scans.rating.rate`` on the latest scan (needs the ``score`` annotation)."""
        life = "latest_geoscan__life_conditions"
        no_life = Q(**{f"{life}__isnull": True}) | Q(**{life: 0})
        ice = Q(latest_geoscan__planet_type__istartswith=ICE_PREFIX) & no_life
        if rating == "ice":
            return queryset.filter(ice)
        queryset = queryset.exclude(ice)
        if rating == "very-good":
            return queryset.filter(score__gte=site.rating_very_good_points)
        if rating == "medium":
            return queryset.filter(score__gte=site.rating_medium_points)
        if rating == "weak":
            return queryset.filter(score__lt=site.rating_medium_points)
        return queryset

    @staticmethod
    def _filter_gravity(queryset, low, high):
        """Planets whose latest scan has a gravity inside the range; unknown gravity is left out."""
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
        """Owners come from the universe app (galaxy views); unknown planets count as not colonised."""
        if occupancy in {"free", "unreserved"}:
            queryset = queryset.filter(occupation__owner__isnull=True)
        if occupancy == "unreserved":
            queryset = queryset.exclude(pk__in=Reservation.objects.active().values("planet_id"))
        if occupancy == "taken":
            queryset = queryset.filter(occupation__owner__isnull=False)
        return queryset


def preset_query(params) -> str:
    """Normalized query string of the filter fields in ``params`` (a QueryDict): known fields
    only, without empty values and paging, in form order. Used to save and to compare presets."""
    pairs = []
    for name in ScanFilterForm.base_fields:
        value = (params.get(name) or "").strip()
        if value:
