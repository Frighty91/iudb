from datetime import timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import submit_required
from core.models import SiteSettings

from .filters import ScanFilterForm
from .models import Planet, ScanReservation

NON_SCANABLE_TYPES = {
    "",
    "nichts",
    "ionensturm",
    "elektrosturm",
    "schwarzes loch",
    "raumverzerrung",
    "gravitative anomalie",
    "gravitationsanomalie",
    "anomalie",
    "nebel",
    "wurmloch",
}

OPEN_SORTS = {
    "galaxy": ["galaxy", "system", "position"],
    "-galaxy": ["-galaxy", "system", "position"],
    "system": ["system", "galaxy", "position"],
    "-system": ["-system", "galaxy", "position"],
    "position": ["position", "galaxy", "system"],
    "-position": ["-position", "galaxy", "system"],
    "planet_type": ["planet_type", "galaxy", "system", "position"],
    "-planet_type": ["-planet_type", "galaxy", "system", "position"],
    "reserved": [F("scan_reservation__user__username").asc(nulls_last=True), "galaxy", "system", "position"],
    "-reserved": [F("scan_reservation__user__username").desc(nulls_last=True), "galaxy", "system", "position"],
    "expires": [F("scan_reservation__expires_at").asc(nulls_last=True), "galaxy", "system", "position"],
    "-expires": [F("scan_reservation__expires_at").desc(nulls_last=True), "galaxy", "system", "position"],
}


def _active_user_count(user) -> int:
    if not getattr(user, "is_authenticated", False):
        return 0
    return ScanReservation.objects.active().filter(user=user).count()


def _base_open_queryset():
    return (
        Planet.objects.filter(latest_geoscan__isnull=True, occupation__owner__isnull=True)
        .exclude(planet_type="")
        .exclude(
            planet_type__iregex=r"^(nichts|ionensturm|elektrosturm|schwarzes loch|raumverzerrung|gravitative anomalie|gravitationsanomalie|anomalie|nebel|wurmloch)$"
        )
        .select_related("scan_reservation", "scan_reservation__user")
    )


def _filter_open_planets(params, user, force_my_reservations=False):
    qs = _base_open_queryset()
    now = timezone.now()

    f_gal = (params.get("f_gal") or "").strip()
    f_sys = (params.get("f_sys") or "").strip()
    f_pos = (params.get("f_pos") or "").strip()
    f_type = (params.get("f_type") or "").strip()
    f_res = (params.get("f_res") or "").strip()
    f_user = (params.get("f_user") or "").strip()
    f_exp = (params.get("f_exp") or "").strip()
    visible_only = bool(params.get("visible_only"))
    my_only = force_my_reservations or bool(params.get("my_only"))
    all_reserved = bool(params.get("all_reserved"))

    if f_gal.isdigit():
        qs = qs.filter(galaxy=int(f_gal))
    if f_sys.isdigit():
        qs = qs.filter(system=int(f_sys))
    if f_pos.isdigit():
        qs = qs.filter(position=int(f_pos))
    if f_type:
        qs = qs.filter(planet_type__icontains=f_type)
    if f_res in {"1", "ja", "yes", "reserviert"}:
        qs = qs.filter(scan_reservation__expires_at__gt=now)
    elif f_res in {"0", "nein", "no", "frei"}:
        qs = qs.filter(Q(scan_reservation__isnull=True) | Q(scan_reservation__expires_at__lte=now))
    if f_user:
        qs = qs.filter(scan_reservation__expires_at__gt=now, scan_reservation__user__username__icontains=f_user)
    if f_exp:
        qs = qs.filter(scan_reservation__expires_at__gt=now)
    if visible_only and user is not None and getattr(user, "visibility_range", ""):
        qs = ScanFilterForm._filter_visibility(qs, user.visibility_range)
    if my_only and getattr(user, "is_authenticated", False):
        qs = qs.filter(scan_reservation__user=user, scan_reservation__expires_at__gt=now)
    elif all_reserved:
        qs = qs.filter(scan_reservation__expires_at__gt=now)

    sort = params.get("sort") or "galaxy"
    order = OPEN_SORTS.get(sort, OPEN_SORTS["galaxy"])
    planets = list(qs.order_by(*order))
    if f_exp:
        planets = [
            p
            for p in planets
            if getattr(p, "scan_reservation", None)
            and p.scan_reservation.is_active
            and f_exp in timezone.localtime(p.scan_reservation.expires_at).strftime("%d.%m.%Y %H:%M")
        ]
    return planets, sort

def _open_context(request, feedback=None, force_my_reservations=False, reserve_gal="", reserve_sys=""):
    site = SiteSettings.load()
    params = request.POST if request.method == "POST" else request.GET
    planets, sort = _filter_open_planets(params, request.user, force_my_reservations=force_my_reservations)
    page = Paginator(planets, 100).get_page(request.GET.get("page"))
    now = timezone.now()
    for p in page:
        res = getattr(p, "scan_reservation", None)
        p.active_scan_res = res if (res is not None and res.expires_at > now) else None
    has_visibility = bool(getattr(request.user, "visibility_range", ""))
    return {
        "page": page,
        "sort": sort,
        "now": now,
        "site": site,
        "reserved_count": _active_user_count(request.user),
        "has_visibility": has_visibility,
        "visible_only": bool(params.get("visible_only")),
        "my_only": force_my_reservations or bool(params.get("my_only")),
        "all_reserved": bool(params.get("all_reserved")) and not force_my_reservations,
        "feedback": feedback,
        "reserve_gal": reserve_gal,
        "reserve_sys": reserve_sys,
        "filters": {
            "f_gal": params.get("f_gal", ""),
            "f_sys": params.get("f_sys", ""),
            "f_pos": params.get("f_pos", ""),
            "f_type": params.get("f_type", ""),
            "f_res": params.get("f_res", ""),
            "f_user": params.get("f_user", ""),
            "f_exp": params.get("f_exp", ""),
        },
    }


def _respond(request, feedback=None, **kwargs):
    """Updated table for htmx; without JavaScript a redirect back to the list with a message."""
    if request.headers.get("HX-Request"):
        return render(request, "scans/_open_scan_table.html", _open_context(request, feedback=feedback, **kwargs))
    if feedback:
        level, text = feedback
        {"error": messages.error, "ok": messages.success}.get(level, messages.info)(request, text)
    return redirect("open_scans")


def open_scans(request):
    context = _open_context(request)
    template = "scans/_open_scan_table.html" if request.headers.get("HX-Request") else "scans/open_scans.html"
    return render(request, template, context)


@require_POST
@submit_required
def open_scan_toggle(request, planet_id):
    site = SiteSettings.load()
    planet = get_object_or_404(Planet, pk=planet_id)
    now = timezone.now()
    feedback = None
    with transaction.atomic():
        Planet.objects.select_for_update().get(pk=planet.pk)
        res = ScanReservation.objects.filter(planet=planet).select_related("user").first()
        if res is not None and res.expires_at > now:
            if res.user_id == request.user.pk or request.user.can_manage_members:
                res.delete()
                AuditEvent.log(request, "scan_reservation.released", f"Scan-Reservierung {planet.coords} aufgehoben")
            else:
                feedback = ("error", f"{planet.coords} ist bereits von {res.user} reserviert.")
        else:
            if _active_user_count(request.user) >= site.max_scan_reservations_per_user:
                feedback = (
                    "error",
                    f"{_active_user_count(request.user)}/{site.max_scan_reservations_per_user} Planeten – Maximum erreicht.",
                )
            else:
                expires = now + timedelta(days=site.scan_reservation_days)
                ScanReservation.objects.update_or_create(
                    planet=planet, defaults={"user": request.user, "expires_at": expires}
                )
                AuditEvent.log(request, "scan_reservation.created", f"Scan-Reservierung {planet.coords}")
    return _respond(request, feedback)


@require_POST
@submit_required
def open_scan_renew(request, planet_id):
    site = SiteSettings.load()
    planet = get_object_or_404(Planet, pk=planet_id)
    res = ScanReservation.objects.filter(planet=planet).first()
    if res is not None and res.is_active and (res.user_id == request.user.pk or request.user.can_manage_members):
        res.expires_at = timezone.now() + timedelta(days=site.scan_reservation_days)
        res.save(update_fields=["expires_at"])
        AuditEvent.log(request, "scan_reservation.renewed", f"Scan-Reservierung {planet.coords} erneuert")
    return _respond(request)


@require_POST
@submit_required
def open_scan_reserve_system(request):
    site = SiteSettings.load()
    raw_gal = (request.POST.get("reserve_gal") or "").strip()
    raw_sys = (request.POST.get("reserve_sys") or "").strip()
    if not (raw_gal.isdigit() and raw_sys.isdigit()):
        feedback = ("error", "Bitte gültige Zahlen für Galaxie und System eingeben.")
        return _respond(request, feedback, reserve_gal=raw_gal, reserve_sys=raw_sys)

    gal, sys_num = int(raw_gal), int(raw_sys)
    now = timezone.now()
    expires = now + timedelta(days=site.scan_reservation_days)

    with transaction.atomic():
        candidates = list(_base_open_queryset().select_for_update().filter(galaxy=gal, system=sys_num))
        to_create, to_update = [], []
        for p in candidates:
            res = getattr(p, "scan_reservation", None)
            if res is None or res.expires_at <= now:
                to_create.append(p)
            elif res.user_id == request.user.pk:
                to_update.append(res)

        current_active = _active_user_count(request.user)
        projected = current_active + len(to_create)
        if projected > site.max_scan_reservations_per_user:
            feedback = (
                "error",
                f"{projected}/{site.max_scan_reservations_per_user} Planeten zu viel reserviert.",
            )
            return _respond(request, feedback, reserve_gal=raw_gal, reserve_sys=raw_sys)

        for p in to_create:
            ScanReservation.objects.update_or_create(
                planet=p, defaults={"user": request.user, "expires_at": expires}
            )
        for res in to_update:
            res.expires_at = expires
            res.save(update_fields=["expires_at"])

    total_affected = len(to_create) + len(to_update)
    if total_affected == 0:
        feedback = ("info", f"Keine freien ungescannten Planeten in {gal}:{sys_num} gefunden.")
    else:
        until_str = timezone.localtime(expires).strftime("%d.%m.%Y %H:%M")
        feedback = ("ok", f"Reservierung von {total_affected} Planeten erfolgreich bis zum {until_str}")
        AuditEvent.log(request, "scan_reservation.system", f"System {gal}:{sys_num} ({total_affected} Planeten) reserviert")

    return _respond(request, feedback, force_my_reservations=True, reserve_gal=raw_gal, reserve_sys=raw_sys)
