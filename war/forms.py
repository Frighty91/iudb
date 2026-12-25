from django import forms

from .models import WarSettings


class WarSettingsForm(forms.ModelForm):
    class Meta:
        model = WarSettings
        fields = ["spy_green_hours", "spy_yellow_hours"]

    def clean(self):
        data = super().clean()
        green, yellow = data.get("spy_green_hours"), data.get("spy_yellow_hours")
        if green is not None and yellow is not None and yellow < green:
            self.add_error("spy_yellow_hours", "Gelb muss mindestens so lange gelten wie Grün.")
        return data
