import json

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import AuditEvent, User
from accounts.permissions import admin_required, submit_required
from core.models import SiteSettings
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


def _build_bookmarklet_href(request) -> str:
    endpoint = request.build_absolute_uri(reverse("bookmarklet_submit"))
    js = (
        f"javascript:(function(){{"
        f"var t=(document.body&&document.body.innerText)||'';"
        f"if(!t.trim()){{alert('Kein Text gefunden.');return;}}"
        f"fetch({json.dumps(endpoint)},{{"
        f"method:'POST',credentials:'include',"
        f"headers:{{'Content-Type':'application/json'}},"
        f"body:JSON.stringify({{text:t}})"
        f"}}).then(function(r){{return r.json();}})"
        f".then(function(d){{alert(d.ok?('iudb: '+d.parser+' ('+d.status_label+')'+(d.message?' - '+d.message:'')):('Fehler: '+(d.error||'Unbekannt')));}})"
        f".catch(function(){{alert('Verbindung zur iudb fehlgeschlagen.');}});"
        f"}})();"
    )
    return js


@submit_required
def paste_new(request):
    site_cfg = SiteSettings.load()
    is_admin = request.user.is_alliance_admin
    target_users = list(User.objects.filter(is_active=True).order_by("username")) if is_admin else []
    target_user = request.user
    if is_admin:
        raw_target_id = request.POST.get("target_user_id") if request.method == "POST" else request.GET.get("user")
        if raw_target_id:
            found = next((u for u in target_users if str(u.pk) == str(raw_target_id)), None)
            if found is not None:
                target_user = found

    if request.method == "POST" and request.POST.get("submit_mode") == "clipboard":
        if not site_cfg.allow_ingest_clipboard:
            raise PermissionDenied("Einfügen aus der Zwischenablage ist deaktiviert.")
        clip_text = (request.POST.get("clipboard_text") or "").strip()
        if clip_text:
            result = submit(clip_text, target_user, source="Zwischenablage")
            if not result.already_known:
                for_who = f" für {target_user.username}" if target_user.pk != request.user.pk else ""
                AuditEvent.log(
                    request,
                    "paste.submitted",
                    f"Text #{result.paste.pk}{for_who} aus Zwischenablage: {result.paste.parser_key or 'nicht erkannt'}"[:250],
                )
            return render(
                request,
                "ingest/result.html",
                {
                    "results": [result],
                    "missing_economy_planet": _missing_economy_planet(target_user),
                },
            )
        messages.error(request, "Die Zwischenablage war leer.")

    form = PasteForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and request.POST.get("submit_mode") != "clipboard" and form.is_valid():
        if not site_cfg.allow_ingest_manual:
            raise PermissionDenied("Manuelles Einfügen ist deaktiviert.")
        results = []
        for source, text in form.texts():
            result = submit(text, target_user, source=source)
            results.append(result)
            if not result.already_known:
                how = "eingefügt" if source == "Eingefügter Text" else f"hochgeladen ({source})"
                for_who = f" für {target_user.username}" if target_user.pk != request.user.pk else ""
                AuditEvent.log(
                    request,
                    "paste.submitted",
                    f"Text #{result.paste.pk}{for_who} {how}: {result.paste.parser_key or 'nicht erkannt'}"[:250],
                )
        return render(
            request,
            "ingest/result.html",
            {
                "results": results,
                "missing_economy_planet": _missing_economy_planet(target_user),
            },
        )
    return render(
        request,
        "ingest/paste_form.html",
        {
            "form": form,
            "parsers": all_parsers(),
            "site_cfg": site_cfg,
            "bookmarklet_href": _build_bookmarklet_href(request),
            "missing_economy_planet": _missing_economy_planet(target_user),
            "is_admin": is_admin,
            "target_users": target_users,
            "selected_target_user": target_user,
        },
    )

def _cors_json(request, data: dict, status: int = 200) -> JsonResponse:
    response = JsonResponse(data, status=status)
    origin = request.headers.get("Origin")
    if origin:
        response["Access-Control-Allow-Origin"] = origin
        response["Access-Control-Allow-Credentials"] = "true"
        response["Access-Control-Allow-Headers"] = "Content-Type, X-CSRFToken"
        response["Access-Control-Allow-Methods"] = "POST, OPTIONS"
    return response


@login_not_required
@csrf_exempt
@require_http_methods(["POST", "OPTIONS"])
def bookmarklet_submit(request):
    if request.method == "OPTIONS":
        return _cors_json(request, {"ok": True})

    site_cfg = SiteSettings.load()
    if not site_cfg.allow_ingest_bookmarklet:
        return _cors_json(request, {"ok": False, "error": "Bookmarklet ist deaktiviert."}, status=403)
    if not request.user.is_authenticated:
        return _cors_json(request, {"ok": False, "error": "Nicht bei iudb angemeldet."}, status=401)
    if not getattr(request.user, "can_submit", False):
        return _cors_json(request, {"ok": False, "error": "Keine Berechtigung zum Einfügen."}, status=403)

    text = request.POST.get("text") or request.POST.get("payload") or ""
    if not text and request.body:
        try:
            body_data = json.loads(request.body.decode("utf-8"))
            if isinstance(body_data, dict):
                text = body_data.get("text") or body_data.get("payload") or ""
        except (ValueError, UnicodeDecodeError):
            pass

    text = (text or "").strip()
    if not text:
        return _cors_json(request, {"ok": False, "error": "Kein Text übergeben."}, status=400)

    result = submit(text, request.user, source="Bookmarklet")
    paste = result.paste
    if not result.already_known:
        AuditEvent.log(
            request,
            "paste.submitted",
            f"Text #{paste.pk} per Bookmarklet eingefügt: {paste.parser_key or 'nicht erkannt'}"[:250],
        )

    return _cors_json(
        request,
        {
            "ok": True,
            "id": paste.pk,
            "parser": paste.parser_key or "nicht erkannt",
            "status": paste.status,
            "status_label": paste.get_status_display(),
            "message": paste.message,
            "already_known": result.already_known,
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
