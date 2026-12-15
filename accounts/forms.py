from django import forms
from django.contrib.auth.forms import UserCreationForm

from .models import Invite, User


class RegisterForm(UserCreationForm):
    class Meta:
        model = User
        fields = ["username", "home_planet"]
        labels = {"username": "Spielname"}
        help_texts = {"username": "Genau so wie im Spiel. Damit meldest du dich auch hier an."}


import re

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
            raise forms.ValidationError("Für die Sichtweite bitte alle vier Felder (von Galaxie/System bis Galaxie/System) ausfüllen oder alle leer lassen.")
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
    role = forms.ChoiceField(label="Rolle", choices=User.Role.choices, initial=User.Role.MEMBER)
    days = forms.IntegerField(label="Gültig (Tage)", min_value=1, max_value=30, initial=7)

    def __init__(self, *args, allow_admin=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not allow_admin:
            self.fields["role"].choices = [c for c in User.Role.choices if c[0] != User.Role.ADMIN]


class MemberEditForm(forms.ModelForm):
    """Full edit form for alliance admins."""

    class Meta:
        model = User
        fields = ["username", "role", "game_rank", "is_active", "home_planet", "notes"]
        labels = {"username": "Spielname", "is_active": "Konto aktiv"}

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user

    def clean(self):
        data = super().clean()
        if self.instance.pk == getattr(self.acting_user, "pk", None):
            if data.get("role") != User.Role.ADMIN or not data.get("is_active"):
                raise forms.ValidationError("Du kannst dir selbst nicht die Admin-Rechte entziehen.")
        if self.instance.role == User.Role.ADMIN and (data.get("role") != User.Role.ADMIN or not data.get("is_active")):
            remaining = User.objects.filter(role=User.Role.ADMIN, is_active=True).exclude(pk=self.instance.pk)
            if not remaining.exists():
                raise forms.ValidationError("Es muss mindestens ein aktiver Admin bleiben.")
        return data


class LeaderMemberEditForm(forms.ModelForm):
    """Edit form for HP/HC: no admin role, only ranks below their own, no admin notes."""

    class Meta:
        model = User
        fields = ["username", "role", "game_rank", "is_active", "home_planet"]
        labels = {"username": "Spielname", "is_active": "Konto aktiv"}

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if getattr(acting_user, "game_rank", "") != User.GameRank.HP:
            self.fields.pop("username", None)
        self.fields["role"].choices = [c for c in User.Role.choices if c[0] != User.Role.ADMIN]
        allowed = [
            (value, label)
            for value, label in User.GameRank.choices
            if User(game_rank=value).rank_level < acting_user.rank_level
        ]
        self.fields["game_rank"].choices = [("", "–")] + allowed


__all__ = ["RegisterForm", "ProfileForm", "InviteForm", "MemberEditForm", "LeaderMemberEditForm", "Invite"]
