import re

from django import forms
from django.contrib.auth.forms import UserCreationForm

from core.models import SiteSettings

from .models import Invite, Role, User


class RegisterForm(UserCreationForm):
    class Meta:
        model = User
        fields = ["username", "home_planet"]
        labels = {"username": "Spielname"}
        help_texts = {"username": "Genau so wie im Spiel. Damit meldest du dich auch hier an."}


class ProfileForm(forms.ModelForm):
    vis_from_gal = forms.IntegerField(label="Galaxie", min_value=1, max_value=99, required=False)
    vis_from_sys = forms.IntegerField(label="System", min_value=1, max_value=999, required=False)
    vis_to_gal = forms.IntegerField(label="Galaxie", min_value=1, max_value=99, required=False)
    vis_to_sys = forms.IntegerField(label="System", min_value=1, max_value=999, required=False)

    class Meta:
        model = User
        fields = ["home_planet", "play_style", "gravity_min", "gravity_max"]
        localized_fields = ["gravity_min", "gravity_max"]  # accept a decimal comma

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("gravity_min", "gravity_max"):
            self.fields[name].min_value = 0
            self.fields[name].widget.attrs.update(inputmode="decimal")
        for name in ("vis_from_gal", "vis_from_sys", "vis_to_gal", "vis_to_sys"):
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

        vals = [cleaned.get(k) for k in ("vis_from_gal", "vis_from_sys", "vis_to_gal", "vis_to_sys")]
        if any(v is not None for v in vals) and not all(v is not None for v in vals):
            raise forms.ValidationError(
                "Für die Sichtweite bitte alle vier Felder (von Galaxie/System bis Galaxie/System) ausfüllen oder alle leer lassen."
            )
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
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

    def __init__(self, *args, allow_admin=True, **kwargs):
        super().__init__(*args, **kwargs)
        qs = Role.objects.all()
        if not allow_admin:
            qs = qs.filter(is_admin=False)
        self.fields["roles"].queryset = qs

class MemberEditForm(forms.ModelForm):
    """Mitglieder bearbeiten mit Einzelrechten pro Feld und Mehrfach-Rollenauswahl."""

    RANK_MODE_CHOICES = [
        ("", "Kein Rang"),
        ("HP", "HP"),
        ("HC", "HC"),
        ("custom", "Freitext"),
    ]

    rank_mode = forms.ChoiceField(
        label="Rang im Spiel",
        choices=RANK_MODE_CHOICES,
        widget=forms.RadioSelect,
        required=False,
    )
    rank_custom = forms.CharField(
        label="Freitext-Rang (max. 8 Zeichen)",
        max_length=8,
        required=False,
    )
    roles = forms.ModelMultipleChoiceField(
        label="Rollen",
        queryset=Role.objects.all(),
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )

    class Meta:
        model = User
        fields = ["username", "roles", "is_active", "home_planet", "notes"]
        labels = {"username": "Spielname", "is_active": "Konto aktiv"}

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user

        # Initialwerte für Rang im Spiel (HP, HC oder Freitext)
        current_rank = (self.instance.game_rank or "").strip()
        if current_rank == "HP":
            self.initial["rank_mode"] = "HP"
        elif current_rank == "HC":
            self.initial["rank_mode"] = "HC"
        elif current_rank:
            self.initial["rank_mode"] = "custom"
            self.initial["rank_custom"] = current_rank
        else:
            self.initial["rank_mode"] = ""

        # Nicht-Admins dürfen keine Admin-Rolle vergeben und keine Admin-Notizen sehen
        if acting_user and not acting_user.is_alliance_admin:
            self.fields["roles"].queryset = Role.objects.filter(is_admin=False)
            self.fields.pop("notes", None)

        # Einzelfreigaben pro Feld prüfen und nicht freigegebene Felder sperren
        if acting_user:
            perm_map = {
                "username": "can_edit_member_name",
                "roles": "can_edit_member_role",
                "rank_mode": "can_edit_member_rank",
                "rank_custom": "can_edit_member_rank",
                "is_active": "can_edit_member_active",
                "home_planet": "can_edit_member_homeplanet",
            }
            for field_name, flag in perm_map.items():
                if field_name in self.fields and not acting_user.has_perm_flag(flag):
                    self.fields[field_name].disabled = True

    def clean(self):
        data = super().clean()
        mode = data.get("rank_mode", "")
        if mode == "HP":
            new_rank = "HP"
        elif mode == "HC":
            new_rank = "HC"
        elif mode == "custom":
            new_rank = (data.get("rank_custom") or "").strip()[:8]
        else:
            new_rank = ""

        self.cleaned_data["game_rank"] = new_rank
        if new_rank != (self.instance.game_rank or ""):
            self.changed_data.append("game_rank")

        roles = data.get("roles")
        has_admin_role = roles.filter(is_admin=True).exists() if roles is not None else False
        is_active = data.get("is_active", self.instance.is_active)

        if self.instance.pk == getattr(self.acting_user, "pk", None):
            if not has_admin_role or not is_active:
                raise forms.ValidationError("Du kannst dir selbst nicht die Admin-Rechte entziehen.")

        if self.instance.roles.filter(is_admin=True).exists() and (not has_admin_role or not is_active):
            remaining = User.objects.filter(roles__is_admin=True, is_active=True).exclude(pk=self.instance.pk).distinct()
            if not remaining.exists():
                raise forms.ValidationError("Es muss mindestens ein aktiver Admin bleiben.")

        return data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.game_rank = self.cleaned_data.get("game_rank", "")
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
            "max_offers_per_user",
            "max_orders_per_user",
        ]


__all__ = ["RegisterForm", "ProfileForm", "InviteForm", "MemberEditForm", "SiteSettingsForm", "Invite"]
