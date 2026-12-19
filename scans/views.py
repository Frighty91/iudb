import csv
from datetime import timedelta
from urllib.parse import parse_qsl

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max, Prefetch
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import submit_required
from core.models import SiteSettings
from ingest.models import Paste
from universe.models import Reservation, SolarSystem

from .filters import PresetForm, ScanFilterForm, preset_query
from .models import FilterPreset, GeoScan, Planet
from .open_scans import open_scan_renew, open_scan_reserve_system, open_scan_toggle, open_scans
from .rating import WEIGHTS, rate, score_info


def _filtered(request):
    form = ScanFilterForm(request.GET or None, user=request.user)
    planets = (
        Planet.objects.filter(latest_geoscan__isnull=False)
        .select_related("latest_geoscan", "latest_geoscan__submitted_by", "occupation__owner__alliance")
        .prefetch_related(
            Prefetch(
                "reservations",
                queryset=Reservation.objects.active().select_related("user"),
                to_attr="active_reservations",
            )
        )
    )
    return form, form.filter(planets)


# Query parameter that shows the unfiltered list instead of loading the default preset.
SHOW_ALL = "alle"


def _preset_context(request):
    current = preset_query(request.GET)
    presets = list(FilterPreset.objects.filter(user=request.user)) if request.user.can_submit else []
    return {
        "presets": presets,
        "current_query": current,
        "current_params": parse_qsl(current),
        "current_preset": next((p for p in presets if p.query == current), None),
        "filter_active": any(name != "sort" and request.GET.get(name) for name in ScanFilterForm.base_fields),
    }


def _scan_list_context(request, feedback=None):
    form, planets = _filtered(request)
    page = Paginator(planets, 100).get_page(request.GET.get("page"))
    site = SiteSettings.load()

    page_planets = list(page)
    galaxies = {p.galaxy for p in page_planets}
    systems_by_key = {(s.galaxy, s.system): s for s in SolarSystem.objects.filter(galaxy__in=galaxies)}
    for planet in page_planets:
        planet.solar_system = systems_by_key.get((planet.galaxy, planet.system))
        planet.active_reservation = planet.active_reservations[0] if planet.active_reservations else None
        occ = getattr(planet, "occupation", None)
        planet.is_free = occ is not None and occ.owner_id is None

    rows = [_rated(planet, planet.latest_geoscan, site) for planet in page_planets]
    return {
        "form": form,
        "page": page,
        "rows": rows,
        "sort": request.GET.get("sort", "life"),
        "site": site,
        "weights": WEIGHTS,
        "show_all": SHOW_ALL,
        "feedback": feedback,
        "htmx": bool(request.headers.get("HX-Request")),
        **_preset_context(request),
    }



def scan_list(request):
    if not request.GET and request.user.can_submit:
        default = FilterPreset.objects.filter(user=request.user, is_default=True).first()
        if default and default.query:
            return redirect(f"{request.path}?{default.query}")
    context = _scan_list_context(request)
    template = "scans/_scan_table.html" if request.headers.get("HX-Request") else "scans/scan_list.html"
    return render(request, template, context)

def _scan_reservation_response(request, feedback=None):
    if request.headers.get("HX-Request"):
        return render(request, "scans/_scan_table.html", _scan_list_context(request, feedback=feedback))
    if feedback:
        level, text = feedback
        getattr(messages, "error" if level == "error" else "success")(request, text)
    query = request.GET.urlencode()
    url = reverse("scan_list")
    return redirect(f"{url}?{query}" if query else url)

@require_POST
@submit_required
def scan_reservation_create(request, planet_id):
    site = SiteSettings.load()
    planet = get_object_or_404(Planet.objects.select_related("occupation__owner"), pk=planet_id)
    occ = getattr(planet, "occupation", None)
    if occ is None or occ.owner_id is not None:
        msg = f"{planet.coords} ist nicht frei."
        return _scan_reservation_response(request, ("error", msg))
    count = Reservation.objects.active().filter(user=request.user).count()
    if count >= site.max_reservations_per_user:
        msg = f"Maximal {site.max_reservations_per_user} aktive Planetenreservierungen erreicht."
        return _scan_reservation_response(request, ("error", msg))
    with transaction.atomic():
        Planet.objects.select_for_update().get(pk=planet.pk)
        taken = Reservation.objects.active().filter(planet=planet).select_related("user").first()
        if taken is not None:
            msg = f"{planet.coords} ist bereits reserviert."
            return _scan_reservation_response(request, ("error", msg))
        Reservation.objects.create(
            planet=planet,
            user=request.user,
            created_by=request.user,
            expires_at=timezone.now() + timedelta(days=site.reservation_days),
        )
        AuditEvent.log(request, "reservation.created", f"{planet.coords} reserviert")
    msg = f"{planet.coords} für {site.reservation_days} Tage reserviert."
    return _scan_reservation_response(request, ("ok", msg))

@require_POST
@submit_required
def scan_reservation_extend(request, pk):
    site = SiteSettings.load()
    res = get_object_or_404(Reservation.objects.select_related("planet"), pk=pk)
    if res.user_id != request.user.pk and not request.user.can_manage_members:
        return _scan_reservation_response(request, ("error", "Keine Berechtigung."))
    if res.is_active:
        res.expires_at = timezone.now() + timedelta(days=site.reservation_days)
        res.save(update_fields=["expires_at"])
        AuditEvent.log(request, "reservation.extended", f"{res.planet.coords} verlängert")
    msg = f"Reservierung für {res.planet.coords} verlängert."
    return _scan_reservation_response(request, ("ok", msg))

@require_POST
@submit_required
def scan_reservation_release(request, pk):
    res = get_object_or_404(Reservation.objects.select_related("planet"), pk=pk)
    if res.user_id != request.user.pk and not request.user.can_manage_members:
        return _scan_reservation_response(request, ("error", "Keine Berechtigung."))
    if res.is_active:
        res.released_at = timezone.now()
        res.release_reason = f"freigegeben von {request.user}"[:100]
        res.save(update_fields=["released_at", "release_reason"])
        AuditEvent.log(request, "reservation.released", f"{res.planet.coords} freigegeben")
    msg = f"Reservierung für {res.planet.coords} freigegeben."
    return _scan_reservation_response(request, ("ok", msg))

def planet_detail(request, galaxy, system, position):
    planet = get_object_or_404(Planet, galaxy=galaxy, system=system, position=position)
    scans = planet.geoscans.select_related("submitted_by", "paste").order_by("-reported_at")
    site = SiteSettings.load()
    occupation = getattr(planet, "occupation", None)
    rows = [_rated(scan, scan, site) for scan in scans]
    context = {
        "planet": planet,
        "scans": rows,
        "latest_points": rows[0][2] if rows else None,
        "occupation": occupation,
        "reservation": Reservation.objects.active().filter(planet=planet).select_related("user").first(),
    }
    return render(request, "scans/planet_detail.html", context)

def scan_csv(request):
    _, planets = _filtered(request)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    stamp = timezone.localtime().strftime("%Y-%m-%d")
    response["Content-Disposition"] = f'attachment; filename="geoscans-{stamp}.csv"'
    response.write("\ufeff")  # BOM so Excel shows umlauts correctly
    writer = csv.writer(response, delimiter=";")
    writer.writerow(
        [
            "Koordinaten",
            "Planetentyp",
            "Lebensbedingungen",
            "Bewertung",
            "Punkte",
            "Eisvorkommen",
            "Eisendichte",
            "Chemiedichte",
            "Eisdichte",
            "Gravitation",
            "Mond",
            "Besonderheiten",
            "Berichtszeit",
            "Eingefügt von",
        ]
    )
    site = SiteSettings.load()
    for planet in planets:
        scan = planet.latest_geoscan
        points = score_info(scan, site)
        writer.writerow(
            [
                planet.coords,
                scan.planet_type,
                _num(scan.life_conditions),
                rate(scan, site, points.value)[1],
                _num(points.value),
                scan.ice_amount if scan.ice_amount is not None else "",
                _num(scan.iron_density),
                _num(scan.chem_density),
                _num(scan.ice_density),
                _num(scan.gravity),
                {True: "ja", False: "nein"}.get(scan.has_moon, ""),
                scan.specials,
                timezone.localtime(scan.reported_at).strftime("%d.%m.%Y %H:%M"),
                scan.submitted_by.username if scan.submitted_by else "",
            ]
        )
    return response


def _rated(obj, scan, site):
    """(object, tier, score) for a table row."""
    points = score_info(scan, site)
    return obj, rate(scan, site, points.value), points


def _num(value):
    if value is None:
        return ""
    return f"{round(value, 2):g}".replace(".", ",")


HIGHSCORE_PERIODS = [("7", "7 Tage"), ("30", "30 Tage"), ("90", "90 Tage"), ("all", "alle")]
SYSTEM_VIEW_PARSERS = ["galaxy_system", "api_system"]


def highscore(request):
    """Ranking of members by submitted geo scans, system views and recognized pastes."""
    period = request.GET.get("period", "30")
    if period not in dict(HIGHSCORE_PERIODS):
        period = "30"
    pastes = Paste.objects.filter(submitted_by__isnull=False, status__in=[Paste.Status.OK, Paste.Status.PARTIAL])
    scans = GeoScan.objects.filter(submitted_by__isnull=False)
    if period != "all":
        since = timezone.now() - timedelta(days=int(period))
        pastes = pastes.filter(submitted_at__gte=since)
        scans = scans.filter(paste__submitted_at__gte=since)

    rows: dict[int, dict] = {}

    def row(user_id):
        return rows.setdefault(user_id, {"geoscans": 0, "systems": 0, "pastes": 0, "last": None})

    for user_id, count in scans.values_list("submitted_by").annotate(n=Count("pk")).order_by():
        row(user_id)["geoscans"] = count
    systems = pastes.filter(parser_key__in=SYSTEM_VIEW_PARSERS)
    for user_id, count in systems.values_list("submitted_by").annotate(n=Count("pk")).order_by():
        row(user_id)["systems"] = count
    totals = pastes.values_list("submitted_by").annotate(n=Count("pk"), last=Max("submitted_at")).order_by()
    for user_id, count, last in totals:
        row(user_id).update(pastes=count, last=last)

    users = get_user_model().objects.in_bulk(rows)
    ranking = [dict(values, user=users[pk]) for pk, values in rows.items() if pk in users]
    ranking.sort(key=lambda r: (-r["geoscans"], -r["systems"], -r["pastes"], r["user"].username.lower()))
    context = {"periods": HIGHSCORE_PERIODS, "period": period, "ranking": ranking}
    return render(request, "scans/highscore.html", context)


def _back_to_list(query):
    url = reverse("scan_list")
    return redirect(f"{url}?{query}" if query else f"{url}?{SHOW_ALL}")


@require_POST
@submit_required
def preset_save(request):
    form = PresetForm(request.POST)
    query = preset_query(request.POST)
    if not form.is_valid():
        messages.error(request, "Bitte einen Namen für den Filter angeben.")
        return _back_to_list(query)
    name, is_default = form.cleaned_data["name"].strip(), form.cleaned_data["is_default"]
    with transaction.atomic():
        if is_default:
            FilterPreset.objects.filter(user=request.user, is_default=True).update(is_default=False)
        preset, created = FilterPreset.objects.update_or_create(
            user=request.user, name=name, defaults={"query": query, "is_default": is_default}
        )
    messages.success(request, f"Filter „{preset.name}“ {'gespeichert' if created else 'aktualisiert'}.")
    return _back_to_list(query)


@require_POST
@submit_required
def preset_delete(request, pk):
    preset = get_object_or_404(FilterPreset, pk=pk, user=request.user)
    preset.delete()
    messages.success(request, f"Filter „{preset.name}“ gelöscht.")
    return _back_to_list(preset_query(request.POST))


@require_POST
@submit_required
def preset_default(request, pk):
    preset = get_object_or_404(FilterPreset, pk=pk, user=request.user)
    with transaction.atomic():
        make_default = not preset.is_default
        FilterPreset.objects.filter(user=request.user, is_default=True).update(is_default=False)
        if make_default:
            preset.is_default = True
            preset.save(update_fields=["is_default"])
    if make_default:
        messages.success(request, f"„{preset.name}“ wird jetzt beim Öffnen der Scanliste geladen.")
    else:
        messages.success(request, "Kein Standardfilter mehr: die Scanliste öffnet ungefiltert.")
    return _back_to_list(preset.query)

__all__ = [
    "scan_list",
    "scan_reservation_create",
    "scan_reservation_extend",
    "scan_reservation_release",
    "open_scans",
    "open_scan_toggle",
    "open_scan_renew",
    "open_scan_reserve_system",
    "planet_detail",
    "scan_csv",
    "highscore",
    "preset_save",
    "preset_delete",
    "preset_default",
]

