"""Wars follow the diplomacy: a war is opened when an alliance's status turns to war and closed when
it leaves war (diplomacy paste or a manual change)."""

from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone

from universe.models import Alliance

from .models import War


@receiver(pre_save, sender=Alliance)
def remember_status(sender, instance, raw=False, **kwargs):
    if raw:
        return
    instance._war_old_status = (
        Alliance.objects.filter(pk=instance.pk).values_list("status", flat=True).first() if instance.pk else None
    )


@receiver(post_save, sender=Alliance)
def track_war(sender, instance, raw=False, **kwargs):
    if raw:
        return
    old = getattr(instance, "_war_old_status", None)
    if instance.status == "war" and old != "war":
        if not War.objects.filter(alliance=instance, ended_at__isnull=True).exists():
            War.objects.create(alliance=instance, started_at=instance.status_since or timezone.now())
    elif old == "war" and instance.status != "war":
        when = instance.status_updated_at or timezone.now()
        War.objects.filter(alliance=instance, ended_at__isnull=True).update(ended_at=when)
