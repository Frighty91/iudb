"""A member's last activity (user, 2026-12-27: "Zuletzt da" in the member list follows what members do, such as
pasting pages, putting up offers or placing orders, not their logins).

Other apps are not imported: their models are looked up by label when the signals are connected, so an app that
is missing is skipped. A new kind of activity only needs a line in ``ACTIVITY_SOURCES``.
"""

from django.apps import apps
from django.db.models import Q
from django.db.models.signals import post_save
from django.utils import timezone

# (model label, field with the member, field with the time)
ACTIVITY_SOURCES = [
    ("ingest.Paste", "submitted_by", "submitted_at"),
    ("logistics.Order", "requester", "created_at"),
    ("logistics.Offer", "provider", "created_at"),
    ("logistics.Delivery", "supplier", "created_at"),
    ("logistics.OfferClaim", "claimer", "created_at"),
    ("sitting.SitterOrder", "created_by", "created_at"),
    ("sitting.SitterEvent", "sitter", "created_at"),
]

_fields = {}


def note_activity(user_id, when=None):
    """Move the member's last activity to ``when`` (now), never back in time."""
    if not user_id:
        return
    when = when or timezone.now()
    User = apps.get_model("accounts", "User")
    User.objects.filter(pk=user_id).filter(Q(last_activity_at__isnull=True) | Q(last_activity_at__lt=when)).update(
        last_activity_at=when
    )


def _on_save(sender, instance, created, raw=False, **kwargs):
    # only new rows by a member; rows loaded from a round archive (raw) do not count as activity now
    if raw or not created:
        return
    user_field, time_field = _fields[sender]
    note_activity(getattr(instance, user_field + "_id", None), getattr(instance, time_field, None))


def connect():
    for label, user_field, time_field in ACTIVITY_SOURCES:
        try:
            model = apps.get_model(label)
        except LookupError:
            continue
        _fields[model] = (user_field, time_field)
        post_save.connect(_on_save, sender=model, dispatch_uid=f"accounts-activity-{label}")
