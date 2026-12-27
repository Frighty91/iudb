import json

from django.db import migrations, models


def from_audit_log(apps, schema_editor):
    """Take over the newest saved profile choices from the audit log (where they were stored before)."""
    AuditEvent = apps.get_model("accounts", "AuditEvent")
    SiteSettings = apps.get_model("core", "SiteSettings")
    event = AuditEvent.objects.filter(action="profile.choices_data").order_by("-pk").first()
    if event is None:
        return
    try:
        saved = json.loads((event.data or {}).get("payload") or event.message)
    except (TypeError, ValueError):
        return
    if isinstance(saved, dict):
        site, _ = SiteSettings.objects.get_or_create(pk=1)
        site.profile_choices = saved
        site.save(update_fields=["profile_choices"])


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0014_roundarchive_values"),
        ("accounts", "0018_user_home_planet_auto"),
    ]

    operations = [
        migrations.AddField(
            model_name="sitesettings",
            name="profile_choices",
            field=models.JSONField(blank=True, default=dict, verbose_name="Auswahlmöglichkeiten für Profile"),
        ),
        migrations.RunPython(from_audit_log, migrations.RunPython.noop),
    ]
