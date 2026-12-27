from django import forms

from .models import SiteSettings


class SiteSettingsForm(forms.ModelForm):
    class Meta:
        model = SiteSettings
        fields = [
            "alliance_name",
            "alliance_tag",
            "game_url",
            "scan_fresh_days",
            "scan_old_days",
            "guests_see_economy",
        ]

    def clean(self):
        data = super().clean()
        if data.get("scan_fresh_days") and data.get("scan_old_days"):
            if data["scan_fresh_days"] >= data["scan_old_days"]:
                self.add_error("scan_fresh_days", "Muss kleiner als „veraltet ab“ sein.")
        return data
