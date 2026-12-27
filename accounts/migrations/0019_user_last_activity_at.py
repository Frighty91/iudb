from django.db import migrations, models
from django.db.models import Max

# kept here as it was when the migration was written (accounts/activity.py may grow)
SOURCES = [
    ("ingest", "Paste", "submitted_by", "submitted_at"),
    ("logistics", "Order", "requester", "created_at"),
    ("logistics", "Offer", "provider", "created_at"),
    ("logistics", "Delivery", "supplier", "created_at"),
    ("logistics", "OfferClaim", "claimer", "created_at"),
    ("sitting", "SitterOrder", "created_by", "created_at"),
    ("sitting", "SitterEvent", "sitter", "created_at"),
]


def fill(apps, schema_editor):
    """The last activity from what is stored already."""
    User = apps.get_model("accounts", "User")
    latest = {}
    for app, name, user_field, time_field in SOURCES:
        try:
            model = apps.get_model(app, name)
        except LookupError:
            continue
        rows = model.objects.exclude(**{user_field: None}).values(user_field).annotate(last=Max(time_field))
        for row in rows:
            uid, last = row[user_field], row["last"]
            if last and (uid not in latest or last > latest[uid]):
                latest[uid] = last
    for uid, last in latest.items():
        User.objects.filter(pk=uid).update(last_activity_at=last)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0018_user_home_planet_auto"),
        ("ingest", "0004_paste_round"),
        ("logistics", "0007_rankingship_costs"),
        ("sitting", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="last_activity_at",
            field=models.DateTimeField(blank=True, editable=False, null=True, verbose_name="Zuletzt aktiv"),
        ),
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
