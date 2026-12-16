import re

from django import forms
from django.contrib.auth.forms import UserCreationForm

from core.models import SiteSettings

from .models import Invite, Role, User

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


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
        localized_fields = ["gravity_min", "gravity_max"]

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

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if acting_user is not None:
            self.fields["roles"].queryset = acting_user.assignable_roles()
        else:
            self.fields["roles"].queryset = Role.objects.filter(is_admin=False)

class MemberEditForm(forms.ModelForm):
    """Mitglieder bearbeiten mit Einzelrechten pro Feld, Spielstil, Farbcode und Rollen-Hierarchie."""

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
        label="Freitext (max. 8 Zeichen)",
        max_length=8,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "z. B. Diplo"}),
    )
    game_rank_color = forms.CharField(
        label="Hintergrundfarbe",
        max_length=7,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "#2563eb", "maxlength": "7"}),
    )
    roles = forms.ModelMultipleChoiceField(
        label="Rollen",
        queryset=Role.objects.all(),
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )

    class Meta:
        model = User
        fields = ["username", "roles", "play_style", "is_active", "home_planet", "notes"]
        labels = {"username": "Spielname", "is_active": "Konto aktiv"}

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user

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

        self.initial["game_rank_color"] = self.instance.game_rank_color or ""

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
                "rank_mode": "can_edit_member_rank",
                "rank_custom": "can_edit_member_rank",
                "game_rank_color": "can_edit_member_rank",
                "play_style": "can_edit_member_playstyle",
                "is_active": "can_edit_member_active",
                "home_planet": "can_edit_member_homeplanet",
            }
            for field_name, flag in perm_map.items():
                if field_name in self.fields and not acting_user.has_perm_flag(flag):
                    self.fields[field_name].disabled = True

    def clean_game_rank_color(self):
        val = (self.cleaned_data.get("game_rank_color") or "").strip()
        if not val:
            return ""
        if not val.startswith("#"):
            val = "#" + val
        if not HEX_COLOR_RE.match(val):
            raise forms.ValidationError("Bitte einen gültigen Hex-Farbcode eingeben (z. B. #2563eb).")
        return val.lower()

    def clean(self):
        data = super().clean()
        mode = data.get("rank_mode", "")
        if mode == "HP":
            new_rank, new_color = "HP", ""
        elif mode == "HC":
            new_rank, new_color = "HC", ""
        elif mode == "custom":
            new_rank = (data.get("rank_custom") or "").strip()[:8]
            new_color = data.get("game_rank_color", "")
        else:
            new_rank, new_color = "", ""

        self.cleaned_data["game_rank"] = new_rank
        self.cleaned_data["game_rank_color"] = new_color
        if new_rank != (self.instance.game_rank or "") or new_color != (self.instance.game_rank_color or ""):
            if "game_rank" not in self.changed_data:
                self.changed_data.append("game_rank")

        if "roles" in data and hasattr(self, "locked_roles") and self.locked_roles.exists():
            data["roles"] = (data["roles"] | self.locked_roles).distinct()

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
        user.game_rank_color = self.cleaned_data.get("game_rank_color", "")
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
