"""Planet reservations ("bitte nicht besiedeln"), shared by the universe and scan list views."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from accounts.models import AuditEvent
from core.models import SiteSettings
from scans.models import Planet

from .models import Reservation


class ReservationError(Exception):
    """A reservation was refused; the message is shown to the user (German)."""


def may_change(user, reservation) -> bool:
    """Own reservation, or a member manager."""
    return reservation.user_id == user.pk or user.can_manage_members


def reserve(request, planet, user, note="") -> Reservation:
    """Reserve ``planet`` for ``user``; raises ``ReservationError`` if the limit is reached or it is taken."""
    site = SiteSettings.load()
    if Reservation.objects.active().filter(user=user).count() >= site.max_reservations_per_user:
        raise ReservationError(
            f"{user} hat bereits die maximale Anzahl von {site.max_reservations_per_user} "
            "aktiven Planetenreservierungen erreicht."
        )
    with transaction.atomic():
        Planet.objects.select_for_update().get(pk=planet.pk)
        taken = Reservation.objects.active().filter(planet=planet).select_related("user").first()
        if taken is not None:
            raise ReservationError(f"{planet.coords} ist schon für {taken.user} reserviert.")
        reservation = Reservation.objects.create(
            planet=planet,
            user=user,
            note=note,
            created_by=request.user,
            expires_at=timezone.now() + timedelta(days=site.reservation_days),
        )
        AuditEvent.log(request, "reservation.created", f"{planet.coords} reserviert für {user}")
    return reservation


def release(request, reservation) -> None:
    if reservation.is_active:
        reservation.released_at = timezone.now()
        reservation.release_reason = f"freigegeben von {request.user}"[:100]
        reservation.save(update_fields=["released_at", "release_reason"])
        AuditEvent.log(request, "reservation.released", f"Reservierung {reservation.planet.coords} freigegeben")


def extend(request, reservation) -> None:
    if reservation.is_active:
        days = SiteSettings.load().reservation_days
        reservation.expires_at = timezone.now() + timedelta(days=days)
        reservation.save(update_fields=["expires_at"])
        AuditEvent.log(request, "reservation.extended", f"Reservierung {reservation.planet.coords} verlängert")
