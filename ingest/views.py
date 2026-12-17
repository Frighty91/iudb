from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import admin_required, submit_required
from economy.models import PlanetStatus

from .forms import PasteForm
from .models import Paste
from .parsers.base import all_parsers
from .services import process, submit


def _can_view_paste(user, paste) -> bool:
    return bool(
        user.is_alliance_admin
        or paste.submitted_by_id == user.pk
        or user.has_perm_flag("can_view_admin_history")
    )


def _can_delete_paste(user, paste) -> bool:
    return bool(
        user.is_alliance_admin
        or paste.submitted_by_id == user.pk
        or user.has_perm_flag("can_delete_parses")
    )


def _missing_economy_planet(user) -> bool:
    return not PlanetStatus.objects.filter(user=user).exists()


@submit_required
def paste_new(request):
    form = PasteForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        results = []
        for source, text in form.texts():
            result = submit(text, request.user, source=source)
            results.append(result)
            if not result.already_known:
                how = "eingefügt" if source == "Eingefügter Text" else f"hochgeladen ({source})"
                AuditEvent.log(
                    request,
                    "paste.submitted",
                    f"Text #{result.paste.pk} {how}: {result.paste.parser_key or 'nicht erkannt'}"[:250],
                )
        return render(
            request,
            "ingest/result.html",
            {
                "results": results,
                "missing_economy_planet": _missing_economy_planet(request.user),
            },
        )
    return render(
        request,
        "ingest/paste_form.html",
        {
            "form": form,
            "parsers": all_parsers(),
            "missing_economy_planet": _missing_economy_planet(request.user),
        },
    )


def paste_list(request):
    pastes = Paste.objects.select_related("submitted_by").defer("text_plain", "text_zlib")
    if not request.user.is_alliance_admin:
        pastes = pastes.filter(submitted_by=request.user)
    status = request.GET.get("status")
    if status in Paste.Status.values:
        pastes = pastes.filter(status=status)
    page = Paginator(pastes, 50).get_page(request.GET.get("page"))
    return render(request, "ingest/paste_list.html", {"page": page, "statuses": Paste.Status.choices})


def paste_detail(request, pk):
    paste = get_object_or_404(Paste.objects.select_related("submitted_by"), pk=pk)
    if not _can_view_paste(request.user, paste):
        raise PermissionDenied
    return render(
        request,
        "ingest/paste_detail.html",
        {
            "paste": paste,
            "parsers": all_parsers(),
            "can_delete": _can_delete_paste(request.user, paste),
        },
    )


@admin_required
@require_POST
def paste_reparse(request, pk):
    paste = get_object_or_404(Paste, pk=pk)
    parser_key = request.POST.get("parser") or None
    process(paste, parser_key=parser_key)
    AuditEvent.log(request, "paste.reparsed", f"Text #{paste.pk} neu ausgewertet ({paste.parser_key})")
    messages.success(request, f"Neu ausgewertet: {paste.get_status_display()}.")
    return redirect("paste_detail", pk=paste.pk)


@require_POST
def paste_delete(request, pk):
    paste = get_object_or_404(Paste, pk=pk)
    if not _can_delete_paste(request.user, paste):
        raise PermissionDenied("Du darfst diesen Eintrag nicht löschen.")
    AuditEvent.log(request, "paste.deleted", f"Text #{paste.pk} samt daraus erzeugten Scans gelöscht")
    paste.delete()
    messages.success(request, "Text und daraus erzeugte Scans gelöscht.")
    return redirect("paste_list")
