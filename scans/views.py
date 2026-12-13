import csv
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Count, Max, Prefetch
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from core.models import SiteSettings
from ingest.models import Paste
from universe.models import Reservation

from .filters import ScanFilterForm
from .models import GeoScan, Planet
from .rating import WEIGHTS, rate, score_info


def _filtered(request):
    form = ScanFilterForm(request.GET or None)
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


def scan_list(request):
    form, planets = _filtered(request)
    page = Paginator(planets, 100).get_page(request.GET.get("page"))
    site = SiteSettings.load()
    rows = [_rated(planet, planet.latest_geoscan, site) for planet in page]
    context = {
        "form": form,
        "page": page,
        "rows": rows,
        "sort": request.GET.get("sort", "life"),
        "site": site,
        "weights": WEIGHTS,
    }
    template = "scans/_scan_table.html" if request.headers.get("HX-Request") else "scans/scan_list.html"
    return render(request, template, context)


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
# Parsers whose pastes count as a system view (text copy or the API's solar system JSON).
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
