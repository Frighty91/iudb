import hmac

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_not_required
from django.db.models import Prefetch
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

from accounts.models import AuditEvent
from accounts.permissions import admin_required
from ingest.models import Paste
from scans.models import GeoScan, Planet
from techtree.models import TechItem

from .forms import SiteSettingsForm
from .metrics import render_metrics
from .models import Round, RoundAccess, RoundArchive, SiteSettings


def home(request):
    context = {
        "planet_count": Planet.objects.count(),
        "geoscan_count": GeoScan.objects.count(),
        "techitem_count": TechItem.objects.filter(is_placeholder=False).count(),
        "recent_pastes": Paste.objects.select_related("submitted_by").order_by("-submitted_at")[:8],
        "recent_scans": GeoScan.objects.select_related("planet", "submitted_by").order_by("-reported_at")[:8],
    }
    return render(request, "core/home.html", context)


@admin_required
def site_settings(request):
    obj = SiteSettings.load()
    form = SiteSettingsForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        AuditEvent.log(request, "settings.changed", "Einstellungen geändert", data=form.cleaned_data)
        messages.success(request, "Einstellungen gespeichert.")
        return redirect("site_settings")
    return render(request, "core/settings.html", {"form": form})


@login_not_required
def healthz(request):
    return HttpResponse("ok", content_type="text/plain")


@login_not_required
@never_cache
def metrics(request):
    """Prometheus metrics. Off unless IUDB_METRICS_TOKEN is set; then a bearer token is required.

    Answers 404 both when disabled and for a wrong token, so the endpoint does not reveal itself.
    """
    token = settings.IUDB_METRICS_TOKEN
    if not token:
        raise Http404
    header = request.headers.get("Authorization", "")
    scheme, _, given = header.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(given.strip().encode(), token.encode()):
        raise Http404
    return HttpResponse(render_metrics(), content_type="text/plain; version=0.0.4; charset=utf-8")


@admin_required
def rounds_admin(request):
    """Administration → Runden (user, 2026-12-27): start a new round or make an earlier one active again. Both
    need two steps: a preview, then the code 0815 and a tick. The active round is always saved first."""
    from . import rounds

    active = Round.active()
    archives = Prefetch("archives", queryset=RoundArchive.objects.defer("data").select_related("created_by"))
    context = {"active": active, "rounds": Round.objects.prefetch_related(archives), "counts": rounds.counts()}
    # who is let in for the active round; shown always, applies only while the switch is on (user, 2026-12-27)
    members = get_user_model().objects.filter(is_active=True).order_by("username")
    allowed = set(RoundAccess.objects.filter(round=active).values_list("user_id", flat=True))
    context["members"] = members
    context["member_rows"] = [(m, m.pk in allowed, m.is_alliance_admin) for m in members]
    if request.method != "POST":
        return render(request, "core/rounds.html", context)
    action = request.POST.get("action")
    target = None
    if action == "approval":
        # switch the approval for the active round on or off; switching on lets in everyone who uses this round
        # already, so nobody is locked out by surprise
        on = bool(request.POST.get("on"))
        if on and not active.approval_required:
            for member in context["members"]:
                RoundAccess.objects.get_or_create(round=active, user=member, defaults={"approved_by": request.user})
        Round.objects.filter(pk=active.pk).update(approval_required=on)
        AuditEvent.log(
            request,
            "round.approval",
            f"Freischaltung für Runde {active.number} {'eingeschaltet' if on else 'ausgeschaltet'}",
        )
        messages.success(
            request,
            f"Freischaltung für Runde {active.number} eingeschaltet: alle bisherigen Mitglieder sind freigeschaltet."
            if on
            else f"Freischaltung für Runde {active.number} ausgeschaltet: alle Mitglieder kommen hinein.",
        )
        return redirect("rounds_admin")
    if action == "access":
        # let members in for the active round (no code needed: nothing is deleted)
        chosen = {int(pk) for pk in request.POST.getlist("users") if pk.isdigit()}
        if request.POST.get("all"):
            chosen = set(context["members"].values_list("pk", flat=True))
        before = set(RoundAccess.objects.filter(round=active).values_list("user_id", flat=True))
        RoundAccess.objects.filter(round=active).exclude(user_id__in=chosen).delete()
        for user_id in chosen - before:
            RoundAccess.objects.create(round=active, user_id=user_id, approved_by=request.user)
        AuditEvent.log(
            request,
            "round.access",
            f"Freischaltung für Runde {active.number}: {len(chosen)} Mitglieder",
            data={"neu": len(chosen - before), "entzogen": len(before - chosen)},
        )
        messages.success(request, f"Für Runde {active.number} freigeschaltet: {len(chosen)} Mitglieder.")
        return redirect("rounds_admin")
    if action == "activate":
        chosen = request.POST.get("round", "")
        target = Round.objects.prefetch_related(archives).filter(pk=chosen).first() if chosen.isdigit() else None
        if target is None or target.is_active or not target.archives.exists():
            messages.error(request, "Diese Runde kann nicht aktiviert werden.")
            return redirect("rounds_admin")
    elif action == "new":
        name = (request.POST.get("name") or "").strip()
        if not name:
            messages.error(request, "Bitte einen Namen für die neue Runde angeben.")
            return redirect("rounds_admin")
        context["name"] = name[:100]
    else:
        return redirect("rounds_admin")
    context.update({"action": action, "target": target})
    if request.POST.get("step") != "run":
        return render(request, "core/rounds_confirm.html", context)
    if request.POST.get("code", "").strip() != rounds.CONFIRM_CODE or not request.POST.get("understood"):
        context["error"] = "Kennzahl falsch oder Bestätigung nicht angehakt. Es wurde nichts geändert."
        return render(request, "core/rounds_confirm.html", context)
    if action == "new":
        new, archive = rounds.start_new_round(context["name"], request.user)
        AuditEvent.log(
            request,
            "round.started",
            f"Neue Runde {new.number} „{new.name}“ gestartet",
            data={"vorher": active.number, "sicherung": archive.pk},
        )
        messages.success(request, f"Runde {new.number} „{new.name}“ gestartet. Runde {active.number} ist gesichert.")
    else:
        archive, skipped = rounds.activate_round(target, request.user)
        AuditEvent.log(
            request,
            "round.activated",
            f"Runde {target.number} „{target.name}“ wieder aktiviert",
            data={"vorher": active.number, "sicherung": archive.pk, "nicht_wiederhergestellt": skipped},
        )
        text = f"Runde {target.number} „{target.name}“ ist wieder aktiv. Runde {active.number} ist gesichert."
        if skipped:
            text += f" {skipped} Einträge verweisen auf inzwischen Gelöschtes und blieben in der Sicherung."
        messages.success(request, text)
    return redirect("rounds_admin")


def round_waiting(request):
    """Shown to members not yet let in for the active round."""
    from .rounds import has_round_access

    if has_round_access(request.user):
        return redirect("home")
    return render(request, "core/round_waiting.html", {"active": Round.active()})
