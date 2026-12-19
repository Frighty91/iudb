import re

from django import forms
from django.contrib.auth.forms import UserCreationForm

from core.models import SiteSettings
from ingest.parsers.util import parse_coords

from .choices_config import LEGACY_PLAYSTYLE_LABELS, load_profile_choices
from .models import Invite, Role, User


def _build_choice_list(
    items: list[dict], empty_label: str, current_value: str = "", legacy_map: dict[str, str] | None = None
):
    choices = [("", empty_label)]
    seen = set()
    for item in items:
        label = item["label"]
        choices.append((label, label))
        seen.add(label.lower())
    raw = (current_value or "").strip()
    if raw:
        mapped = legacy_map.get(raw.lower(), raw) if legacy_map else raw
        if mapped.lower() not in seen:
            choices.append((mapped, mapped))
    return choices


def _normalize_choice_value(value: str, legacy_map: dict[str, str] | None = None) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    return legacy_map.get(raw.lower(), raw) if legacy_map else raw


def _fleeter_queryset(exclude_user=None):
    qs = User.objects.filter(is_active=True).order_by("username")
    if getattr(exclude_user, "pk", None):
        qs = qs.exclude(pk=exclude_user.pk)
    return qs


class RegisterForm(UserCreationForm):
    class Meta:
        model = User
        fields = ["username", "home_planet"]
        labels = {"username": "Spielname"}
        help_texts = {"username": "Genau so wie im Spiel. Damit meldest du dich auch hier an."}


class ProfileForm(forms.ModelForm):
    home_gal = forms.IntegerField(label="Galaxie", min_value=1, max_value=99, required=False)
    home_sys = forms.IntegerField(label="System", min_value=1, max_value=999, required=False)
    home_pos = forms.IntegerField(label="Planet", min_value=1, max_value=20, required=False)

    game_rank = forms.ChoiceField(label="Rang im Spiel", required=False)
    play_style = forms.ChoiceField(label="Spielstil", required=False)
    assigned_fleeter = forms.ModelChoiceField(
        label="Zugeordneter Fleeter",
        queryset=User.objects.none(),
        required=False,
        empty_label="– Kein zugeordneter Fleeter –",
    )
    government = forms.ChoiceField(label="Staatsform", required=False)

    auto_visibility = forms.TypedChoiceField(
        label="Sichtweite-Modus",
        choices=[("1", "Automatische Sichtweite"), ("0", "Manuell (von … bis …)")],
        coerce=lambda v: v == "1",
        widget=forms.RadioSelect,
        required=False,
    )
    vis_from_gal = forms.IntegerField(label="Galaxie", min_value=1, max_value=99, required=False)
    vis_from_sys = forms.IntegerField(label="System", min_value=1, max_value=999, required=False)
    vis_to_gal = forms.IntegerField(label="Galaxie", min_value=1, max_value=99, required=False)
    vis_to_sys = forms.IntegerField(label="System", min_value=1, max_value=999, required=False)

    class Meta:
        model = User
        fields = ["game_rank", "play_style", "assigned_fleeter", "government", "gravity_min", "gravity_max"]
        localized_fields = ["gravity_min", "gravity_max"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        cfg = load_profile_choices()
        self.government_items = cfg["governments"]
        self.fields["assigned_fleeter"].queryset = _fleeter_queryset(self.instance)

        cur_rank = _normalize_choice_value(getattr(self.instance, "game_rank", ""))
        cur_style = _normalize_choice_value(getattr(self.instance, "play_style", ""), LEGACY_PLAYSTYLE_LABELS)
        cur_gov = _normalize_choice_value(getattr(self.instance, "government", ""))

        self.fields["game_rank"].choices = _build_choice_list(cfg["ranks"], "– Kein Rang –", cur_rank)
        self.fields["play_style"].choices = _build_choice_list(
            cfg["playstyles"], "– Kein Spielstil –", cur_style, LEGACY_PLAYSTYLE_LABELS
        )
        self.fields["government"].choices = _build_choice_list(cfg["governments"], "– Keine Staatsform –", cur_gov)

        self.initial["game_rank"] = cur_rank
        self.initial["play_style"] = cur_style
        self.initial["government"] = cur_gov
        self.initial["auto_visibility"] = "1" if getattr(self.instance, "auto_visibility", True) else "0"

        home = parse_coords(getattr(self.instance, "home_planet", ""))
        if home:
            self.initial["home_gal"], self.initial["home_sys"], self.initial["home_pos"] = home

        for name in ("gravity_min", "gravity_max"):
            self.fields[name].min_value = 0
            self.fields[name].widget.attrs.update(inputmode="decimal")
        for name in ("home_gal", "home_sys", "home_pos", "vis_from_gal", "vis_from_sys", "vis_to_gal", "vis_to_sys"):
            self.fields[name].widget.attrs.update(inputmode="numeric")

        if self.instance and self.instance.visibility_range:
            m = re.match(r"^\s*(\d+):(\d+)\s*bis\s*(\d+):(\d+)\s*$", str(self.instance.visibility_range))
            if m:
                self.initial["vis_from_gal"] = int(m.group(1))
                self.initial["vis_from_sys"] = int(m.group(2))
                self.initial["vis_to_gal"] = int(m.group(3))
                self.initial["vis_to_sys"] = int(m.group(4))

    def clean(self):
        cleaned = super().clean()
        low, high = cleaned.get("gravity_min"), cleaned.get("gravity_max")
        if low is not None and high is not None and low > high:
            self.add_error("gravity_max", "Muss mindestens so groß sein wie „Gravitation ab“.")

        home_vals = [cleaned.get(k) for k in ("home_gal", "home_sys", "home_pos")]
        if any(v is not None for v in home_vals) and not all(v is not None for v in home_vals):
            raise forms.ValidationError(
                "Für den Heimatplaneten bitte Galaxie, System und Planet vollständig angeben oder alle leer lassen."
            )

        if not cleaned.get("auto_visibility", True):
            vals = [cleaned.get(k) for k in ("vis_from_gal", "vis_from_sys", "vis_to_gal", "vis_to_sys")]
            if any(v is not None for v in vals) and not all(v is not None for v in vals):
                raise forms.ValidationError(
                    "Für die Sichtweite bitte alle vier Felder (von Galaxie/System bis Galaxie/System) ausfüllen oder alle leer lassen."
                )
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        hg, hs, hp = (
            self.cleaned_data.get("home_gal"),
            self.cleaned_data.get("home_sys"),
            self.cleaned_data.get("home_pos"),
        )
        user.home_planet = f"{hg}:{hs}:{hp}" if all(v is not None for v in (hg, hs, hp)) else ""
        user.auto_visibility = bool(self.cleaned_data.get("auto_visibility", True))
        if not user.auto_visibility:
            fg, fs = self.cleaned_data.get("vis_from_gal"), self.cleaned_data.get("vis_from_sys")
            tg, ts = self.cleaned_data.get("vis_to_gal"), self.cleaned_data.get("vis_to_sys")
            user.visibility_range = f"{fg}:{fs} bis {tg}:{ts}" if all(v is not None for v in (fg, fs, tg, ts)) else ""
        if commit:
            user.save()
        return user


class InviteForm(forms.Form):
    note = forms.CharField(label="Für wen / Notiz", max_length=100, required=False)
    roles = forms.ModelMultipleChoiceField(
        label="Rollen",
        queryset=Role.objects.all(),
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )
    days = forms.IntegerField(label="Gültig (Tage)", min_value=1, max_value=30, initial=7)

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if acting_user is not None:
            self.fields["roles"].queryset = acting_user.assignable_roles()
        else:
            self.fields["roles"].queryset = Role.objects.filter(is_admin=False)


class MemberEditForm(forms.ModelForm):
    """Mitglieder bearbeiten mit Auswahl-Kategorien, Heimatplanet-Koordinaten und Sichtweite-Modus."""

    game_rank = forms.ChoiceField(label="Rang im Spiel", required=False)
    play_style = forms.ChoiceField(label="Spielstil", required=False)
    assigned_fleeter = forms.ModelChoiceField(
        label="Zugeordneter Fleeter",
        queryset=User.objects.none(),
        required=False,
        empty_label="– Kein zugeordneter Fleeter –",
    )
    government = forms.ChoiceField(label="Staatsform", required=False)

    home_gal = forms.IntegerField(label="Galaxie", min_value=1, max_value=99, required=False)
    home_sys = forms.IntegerField(label="System", min_value=1, max_value=999, required=False)
    home_pos = forms.IntegerField(label="Planet", min_value=1, max_value=20, required=False)

    auto_visibility = forms.TypedChoiceField(
        label="Sichtweite-Modus",
        choices=[("1", "Automatische Sichtweite"), ("0", "Manuell (von … bis …)")],
        coerce=lambda v: v == "1",
        widget=forms.RadioSelect,
        required=False,
    )
    vis_from_gal = forms.IntegerField(label="Galaxie", min_value=1, max_value=99, required=False)
    vis_from_sys = forms.IntegerField(label="System", min_value=1, max_value=999, required=False)
    vis_to_gal = forms.IntegerField(label="Galaxie", min_value=1, max_value=99, required=False)
    vis_to_sys = forms.IntegerField(label="System", min_value=1, max_value=999, required=False)

    roles = forms.ModelMultipleChoiceField(
        label="Rollen",
        queryset=Role.objects.all(),
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )

    class Meta:
        model = User
        fields = ["username", "roles", "game_rank", "play_style", "assigned_fleeter", "government", "is_active", "notes"]
        labels = {"username": "Spielname", "is_active": "Konto aktiv"}

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user
        cfg = load_profile_choices()
        self.government_items = cfg["governments"]
        self.fields["assigned_fleeter"].queryset = _fleeter_queryset(self.instance)

        cur_rank = _normalize_choice_value(getattr(self.instance, "game_rank", ""))
        cur_style = _normalize_choice_value(getattr(self.instance, "play_style", ""), LEGACY_PLAYSTYLE_LABELS)
        cur_gov = _normalize_choice_value(getattr(self.instance, "government", ""))

        self.fields["game_rank"].choices = _build_choice_list(cfg["ranks"], "– Kein Rang –", cur_rank)
        self.fields["play_style"].choices = _build_choice_list(
            cfg["playstyles"], "– Kein Spielstil –", cur_style, LEGACY_PLAYSTYLE_LABELS
        )
        self.fields["government"].choices = _build_choice_list(cfg["governments"], "– Keine Staatsform –", cur_gov)

        self.initial["game_rank"] = cur_rank
        self.initial["play_style"] = cur_style
        self.initial["government"] = cur_gov
        self.initial["auto_visibility"] = "1" if getattr(self.instance, "auto_visibility", True) else "0"

        home = parse_coords(getattr(self.instance, "home_planet", ""))
        if home:
            self.initial["home_gal"], self.initial["home_sys"], self.initial["home_pos"] = home

        if self.instance and self.instance.visibility_range:
            m = re.match(r"^\s*(\d+):(\d+)\s*bis\s*(\d+):(\d+)\s*$", str(self.instance.visibility_range))
            if m:
                self.initial["vis_from_gal"] = int(m.group(1))
                self.initial["vis_from_sys"] = int(m.group(2))
                self.initial["vis_to_gal"] = int(m.group(3))
                self.initial["vis_to_sys"] = int(m.group(4))

        if acting_user:
            if not acting_user.is_alliance_admin:
                self.fields.pop("notes", None)
                self.allowed_roles = acting_user.assignable_roles()
                self.locked_roles = self.instance.roles.exclude(
                    pk__in=self.allowed_roles.values_list("pk", flat=True)
                )
                self.fields["roles"].queryset = self.allowed_roles
            else:
                self.allowed_roles = Role.objects.all()
                self.locked_roles = Role.objects.none()

            perm_map = {
                "username": "can_edit_member_name",
                "roles": "can_edit_member_role",
                "game_rank": "can_edit_member_rank",
                "play_style": "can_edit_member_playstyle",
                "assigned_fleeter": "can_edit_member_playstyle",
                "government": "can_edit_member_playstyle",
                "is_active": "can_edit_member_active",
                "home_gal": "can_edit_member_homeplanet",
                "home_sys": "can_edit_member_homeplanet",
                "home_pos": "can_edit_member_homeplanet",
                "auto_visibility": "can_edit_member_homeplanet",
                "vis_from_gal": "can_edit_member_homeplanet",
                "vis_from_sys": "can_edit_member_homeplanet",
                "vis_to_gal": "can_edit_member_homeplanet",
                "vis_to_sys": "can_edit_member_homeplanet",
            }
            for field_name, flag in perm_map.items():
                if field_name in self.fields and not acting_user.has_perm_flag(flag):
                    self.fields[field_name].disabled = True
        else:
            self.allowed_roles = Role.objects.all()
            self.locked_roles = Role.objects.none()

        self.role_display_items = self._build_role_display_items()

    def _build_role_display_items(self):
        allowed_ids = set(self.allowed_roles.values_list("pk", flat=True))
        if self.is_bound:
            raw_selected = self.data.getlist(self.add_prefix("roles"))
            selected_ids = {int(pk) for pk in raw_selected if str(pk).isdigit() and int(pk) in allowed_ids}
            selected_ids.update(self.locked_roles.values_list("pk", flat=True))
        else:
            selected_ids = set(self.instance.roles.values_list("pk", flat=True)) if self.instance.pk else set()

        roles_disabled = self.fields["roles"].disabled
        items = []
        for idx, role in enumerate(Role.objects.all()):
            can_edit_this_role = (not roles_disabled) and (role.pk in allowed_ids)
            items.append(
                {
                    "id": role.pk,
                    "input_id": f"id_roles_{idx}",
                    "name": role.name,
                    "checked": role.pk in selected_ids,
                    "disabled": not can_edit_this_role,
                }
            )
        return items

    def clean(self):
        data = super().clean()

        home_vals = [data.get(k) for k in ("home_gal", "home_sys", "home_pos")]
        if any(v is not None for v in home_vals) and not all(v is not None for v in home_vals):
            raise forms.ValidationError(
                "Für den Heimatplaneten bitte Galaxie, System und Planet vollständig angeben oder alle leer lassen."
            )

        if not data.get("auto_visibility", True):
            vals = [data.get(k) for k in ("vis_from_gal", "vis_from_sys", "vis_to_gal", "vis_to_sys")]
            if any(v is not None for v in vals) and not all(v is not None for v in vals):
                raise forms.ValidationError(
                    "Für die Sichtweite bitte alle vier Felder (von Galaxie/System bis Galaxie/System) ausfüllen oder alle leer lassen."
                )

        if "roles" in data and hasattr(self, "locked_roles") and self.locked_roles.exists():
            data["roles"] = (data["roles"] | self.locked_roles).distinct()

        roles = data.get("roles")
        was_admin = self.instance.roles.filter(is_admin=True).exists()
        has_admin_role = roles.filter(is_admin=True).exists() if roles is not None else was_admin
        is_active = data.get("is_active", self.instance.is_active)

        if self.instance.pk == getattr(self.acting_user, "pk", None):
            if (was_admin and not has_admin_role) or (self.instance.is_active and not is_active):
                raise forms.ValidationError(
                    "Du kannst dir selbst nicht die Admin-Rechte entziehen oder dein eigenes Konto deaktivieren."
                )

        if was_admin and (not has_admin_role or not is_active):
            remaining = User.objects.filter(roles__is_admin=True, is_active=True).exclude(pk=self.instance.pk).distinct()
            if not remaining.exists():
                raise forms.ValidationError("Es muss mindestens ein aktiver Admin bleiben.")

        return data

    def save(self, commit=True):
        user = super().save(commit=False)
        hg, hs, hp = (
            self.cleaned_data.get("home_gal"),
            self.cleaned_data.get("home_sys"),
            self.cleaned_data.get("home_pos"),
        )
        user.home_planet = f"{hg}:{hs}:{hp}" if all(v is not None for v in (hg, hs, hp)) else ""
        user.auto_visibility = bool(self.cleaned_data.get("auto_visibility", True))
        if not user.auto_visibility:
            fg, fs = self.cleaned_data.get("vis_from_gal"), self.cleaned_data.get("vis_from_sys")
            tg, ts = self.cleaned_data.get("vis_to_gal"), self.cleaned_data.get("vis_to_sys")
            user.visibility_range = f"{fg}:{fs} bis {tg}:{ts}" if all(v is not None for v in (fg, fs, tg, ts)) else ""
        if commit:
            user.save()
            self.save_m2m()
        return user


class SiteSettingsForm(forms.ModelForm):
    class Meta:
        model = SiteSettings
        fields = [
            "parser_history_limit",
            "max_reservations_per_user",
            "reservation_days",
            "max_scan_reservations_per_user",
            "scan_reservation_days",
            "max_offers_per_user",
            "max_orders_per_user",
            "allow_ingest_manual",
            "allow_ingest_clipboard",
            "allow_ingest_bookmarklet",
        ]


__all__ = ["RegisterForm", "ProfileForm", "InviteForm", "MemberEditForm", "SiteSettingsForm", "Invite"]
