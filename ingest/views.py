import html
import json
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import AuditEvent, User
from accounts.permissions import admin_required, submit_required
from core.models import SiteSettings
from economy.models import PlanetStatus

from .bookmarklet import pages_bookmarklet_href
from .forms import PasteForm
from .models import Paste
from .parsers.base import all_parsers
from .services import process, submit


def _own_or_allowed(user, paste, flag) -> bool:
    return bool(user.is_alliance_admin or paste.submitted_by_id == user.pk or user.has_perm_flag(flag))


def _log_submit(request, result, how):
    if not result.already_known:
        parsed = result.paste.parser_key or "nicht erkannt"
        AuditEvent.log(request, "paste.submitted", f"Text #{result.paste.pk}{how}: {parsed}"[:250])


def _result_page(request, results, target_user):
    context = {"results": results, "missing_economy_planet": _missing_economy_planet(target_user)}
    return render(request, "ingest/result.html", context)


def _missing_economy_planet(user) -> bool:
    return not PlanetStatus.objects.filter(user=user).exists()


def _build_bookmarklet_href(request) -> str:
    endpoint = request.build_absolute_uri(reverse("bookmarklet_submit"))
    if endpoint.startswith("http://") and not any(h in endpoint for h in ("127.0.0.1", "localhost")):
        endpoint = "https://" + endpoint[len("http://") :]
    js = (
        f"javascript:(function(){{"
        f"var t=(document.body&&document.body.innerText)||'';"
        f"if(!t.trim()){{alert('Kein Text gefunden.');return;}}"
        f"var u={json.dumps(endpoint)};"
        # The window opens right on the click and is pointed at iudb once the text is in the clipboard. Firefox
        # may block a bookmarklet's popup anyway (user, 2027-01-01): then a button over the page does it, since a
        # click on it counts as the member's own action.
        f"function send(){{"
        f"var w=window.open('about:blank','iudb_submit','width=460,height=260');"
        f"if(!w)return false;"
        f"function go(){{try{{w.location.href=u;}}catch(e){{window.open(u,'iudb_submit');}}}}"
        f"if(navigator.clipboard&&navigator.clipboard.writeText){{navigator.clipboard.writeText(t).then(go,go);}}"
        f"else{{go();}}return true;}}"
        f"if(send())return;"
        f"var d=document.createElement('div');"
        # no "%" or "#" in this raw javascript: link (browsers decode %-escapes and cut at "#")
        f"d.setAttribute('style','position:fixed;z-index:2147483647;left:0;right:0;top:20px;margin:0 auto;"
        f"width:max-content;max-width:90vw;background:rgb(20,24,33);color:rgb(238,238,255);"
        f"border:1px solid rgb(74,144,217);border-radius:10px;padding:14px 16px;"
        f"font:15px/1.4 system-ui,sans-serif;text-align:center');"
        f"d.textContent='iudb: Der Browser hat das Fenster blockiert. ';"
        f"var b=document.createElement('button');b.textContent='An iudb senden';"
        f"b.setAttribute('style','font:inherit;padding:8px 16px;margin-left:6px;border:0;border-radius:8px;"
        f"background:rgb(74,144,217);color:white');"
        f"b.onclick=function(){{if(send())d.remove();"
        f"else alert('iudb: Wieder blockiert. Bitte Pop-ups für iceuniverse.de erlauben.');}};"
        f"d.appendChild(b);document.body.appendChild(d);"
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

    for_who = f" für {target_user.username}" if target_user.pk != request.user.pk else ""
    if request.method == "POST" and request.POST.get("submit_mode") == "clipboard":
        if not site_cfg.allow_ingest_clipboard:
            raise PermissionDenied("Einfügen aus der Zwischenablage ist deaktiviert.")
        clip_text = (request.POST.get("clipboard_text") or "").strip()
        if clip_text:
            result = submit(clip_text, target_user, source="Zwischenablage")
            _log_submit(request, result, f"{for_who} aus Zwischenablage")
            return _result_page(request, [result], target_user)
        messages.error(request, "Die Zwischenablage war leer.")

    form = PasteForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and request.POST.get("submit_mode") != "clipboard" and form.is_valid():
        if not site_cfg.allow_ingest_manual:
            raise PermissionDenied("Manuelles Einfügen ist deaktiviert.")
        results = []
        for source, text in form.texts():
            result = submit(text, target_user, source=source)
            results.append(result)
            how = "eingefügt" if source == "Eingefügter Text" else f"hochgeladen ({source})"
            _log_submit(request, result, f"{for_who} {how}")
        return _result_page(request, results, target_user)
    return render(
        request,
        "ingest/paste_form.html",
        {
            "form": form,
            "parsers": all_parsers(),
            "site_cfg": site_cfg,
            "bookmarklet_href": _build_bookmarklet_href(request),
            "pages_bookmarklet_href": pages_bookmarklet_href(request),
            "missing_economy_planet": _missing_economy_planet(target_user),
            "is_admin": is_admin,
            "target_users": target_users,
            "selected_target_user": target_user,
        },
    )


def _bookmarklet_popup_html(title: str, detail: str = "", ok: bool = True, auto_close: bool = True) -> HttpResponse:
    color = "#2b8a3e" if ok else "#c92a2a"
    close_script = "<script>setTimeout(function(){window.close();}, 2000);</script>" if auto_close else ""
    body = (
        "<!doctype html><html lang='de'><head><meta charset='utf-8'><title>iudb</title></head>"
        "<body style='font-family:system-ui,sans-serif;background:#13171f;color:#e9ecef;padding:1.5rem;margin:0;'>"
        f"<div style='border-left:4px solid {color};padding-left:0.9rem;'>"
        f"<h3 style='margin:0 0 0.4rem 0;'>{html.escape(title)}</h3>"
        f"<p style='margin:0;color:#adb5bd;'>{html.escape(detail)}</p>"
        "</div>"
        "<p style='margin-top:1.2rem;'><button onclick='window.close()' "
        "style='padding:0.4rem 0.8rem;cursor:pointer;'>Schließen</button></p>"
        f"{close_script}</body></html>"
    )
    return HttpResponse(body, status=200 if ok else 400)


def _popup_error(title: str, detail: str) -> HttpResponse:
    return _bookmarklet_popup_html(title, detail, ok=False, auto_close=False)


@login_not_required
@csrf_exempt
@require_http_methods(["GET", "POST"])
def bookmarklet_submit(request):
    site_cfg = SiteSettings.load()
    if not site_cfg.allow_ingest_bookmarklet:
        return _popup_error("Bookmarklet deaktiviert", "Der Administrator hat diese Funktion deaktiviert.")
    if not request.user.is_authenticated:
        return _popup_error("Nicht bei iudb angemeldet", "Bitte zuerst in iudb einloggen und erneut versuchen.")
    if not getattr(request.user, "can_submit", False):
        return _popup_error("Keine Berechtigung", "Dein Konto darf keine Berichte einfügen.")

    if request.method == "GET":
        bridge = (
            "<!doctype html><html lang='de'><head><meta charset='utf-8'><title>iudb</title></head>"
            "<body style='font-family:system-ui,sans-serif;background:#13171f;color:#e9ecef;padding:1.5rem;'>"
            "<p id='msg'>Wird aus Zwischenablage an iudb gesendet…</p>"
            "<button id='btn' hidden style='padding:0.5rem 1rem;cursor:pointer;font-weight:600;'>"
            "📋 Jetzt einfügen & auswerten</button>"
            "<form id='f' method='POST'><textarea name='text' id='t' hidden></textarea></form>"
            "<script>"
            "async function sendClip(){"
            "try{var txt=await navigator.clipboard.readText();"
            "if(txt&&txt.trim()){document.getElementById('t').value=txt;document.getElementById('f').submit();return;}"
            "document.getElementById('msg').textContent='Zwischenablage ist leer.';"
            "}catch(e){"
            "document.getElementById('msg').textContent='Bitte Klick bestätigen, um die Zwischenablage zu senden:';"
            "document.getElementById('btn').hidden=false;"
            "}}"
            "document.getElementById('btn').addEventListener('click',sendClip);"
            "sendClip();"
            "</script></body></html>"
        )
        return HttpResponse(bridge)

    text = (request.POST.get("text") or request.POST.get("payload") or "").strip()
    if not text:
        return _popup_error("Kein Text gefunden", "Auf der Seite wurde kein verwertbarer Text erkannt.")

    result = submit(text, request.user, source="Bookmarklet")
    paste = result.paste
    _log_submit(request, result, " per Bookmarklet eingefügt")

    parser_name = paste.parser_key or "nicht erkannt"
    title = f"✅ {parser_name} ({paste.get_status_display()})"
    detail = "Bereits vorhanden." if result.already_known else (paste.message or "Erfolgreich gespeichert.")
    return _bookmarklet_popup_html(title, detail, ok=True, auto_close=True)


def paste_list(request):
    pastes = Paste.objects.select_related("submitted_by").defer("text_plain", "text_zlib")
    if not request.user.is_alliance_admin:
        pastes = pastes.filter(submitted_by=request.user)
    # filter row in the table head (user, 2026-12-30)
    parsers = sorted(set(pastes.exclude(parser_key="").values_list("parser_key", flat=True).distinct()))
    users = (
        User.objects.filter(pk__in=pastes.values("submitted_by")).order_by("username")
        if request.user.is_alliance_admin
        else []
    )
    filters = {key: (request.GET.get(key) or "").strip() for key in ("nr", "datum", "von", "parser", "status")}
    if filters["nr"].isdigit():
        pastes = pastes.filter(pk=int(filters["nr"]))
    if filters["datum"]:
        try:
            pastes = pastes.filter(submitted_at__date=date.fromisoformat(filters["datum"]))
        except ValueError:
            filters["datum"] = ""
    if filters["von"].isdigit() and request.user.is_alliance_admin:
        pastes = pastes.filter(submitted_by_id=int(filters["von"]))
    if filters["parser"] == "-":
        pastes = pastes.filter(parser_key="")
    elif filters["parser"]:
        pastes = pastes.filter(parser_key=filters["parser"])
    if filters["status"] in Paste.Status.values:
        pastes = pastes.filter(status=filters["status"])
    page = Paginator(pastes, 50).get_page(request.GET.get("page"))
    return render(
        request,
        "ingest/paste_list.html",
        {
            "page": page,
            "statuses": Paste.Status.choices,
            "parsers": parsers,
            "users": users,
            "filters": filters,
            "filtered": any(filters.values()),
        },
    )


def paste_detail(request, pk):
    paste = get_object_or_404(Paste.objects.select_related("submitted_by"), pk=pk)
    if not _own_or_allowed(request.user, paste, "can_view_admin_history"):
        raise PermissionDenied
    return render(
        request,
        "ingest/paste_detail.html",
        {
            "paste": paste,
            "parsers": all_parsers(),
            "can_delete": _own_or_allowed(request.user, paste, "can_delete_parses"),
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
    if not _own_or_allowed(request.user, paste, "can_delete_parses"):
        raise PermissionDenied("Du darfst diesen Eintrag nicht löschen.")
    AuditEvent.log(request, "paste.deleted", f"Text #{paste.pk} samt daraus erzeugten Scans gelöscht")
    paste.delete()
    messages.success(request, "Text und daraus erzeugte Scans gelöscht.")
    return redirect("paste_list")


PAGES_MAX = 5
PAGE_TEXT_MAX = 2_000_000


@require_http_methods(["GET", "POST"])
def pages_bookmarklet(request):
    """Window of the bookmarklet "Planetenübersicht/Gebäude/Forschung/Wirtschaft senden"
    (see docs/pages-bookmarklet.md): GET shows it and waits for the page texts from the game tab, POST (JSON,
    from that window) files each text like a paste."""
    site_cfg = SiteSettings.load()
    if not site_cfg.allow_ingest_bookmarklet:
        return _popup_error("Bookmarklet deaktiviert", "Der Administrator hat diese Funktion deaktiviert.")
    if not getattr(request.user, "can_submit", False):
        return _popup_error("Keine Berechtigung", "Dein Konto darf keine Berichte einfügen.")
    if request.method == "GET":
        response = render(request, "ingest/pages_bookmarklet.html")
        # the game tab must keep its handle on this window to hand over the pages: Django's default
        # "same-origin" opener policy would cut the two windows apart (user, 2026-12-26: no answer)
        response["Cross-Origin-Opener-Policy"] = "unsafe-none"
        return response
    try:
        pages = json.loads(request.body).get("pages")
    except (ValueError, AttributeError):
        pages = None
    if not isinstance(pages, list) or not pages or len(pages) > PAGES_MAX:
        return JsonResponse({"error": "Keine gültigen Seiten erhalten."}, status=400)
    results = []
    for page in pages:
        name = str((page or {}).get("name") or "Seite")[:40] if isinstance(page, dict) else "Seite"
        text = (page.get("text") or "").strip() if isinstance(page, dict) else ""
        if not text or len(text) > PAGE_TEXT_MAX:
            results.append({"page": name, "title": "kein Text", "detail": ""})
            continue
        result = submit(text, request.user, source="Bookmarklet")
        _log_submit(request, result, f" per Bookmarklet (3 Seiten: {name}) eingefügt")
        paste = result.paste
        detail = "Bereits vorhanden." if result.already_known else (paste.message or "")
        title = f"{paste.parser_key or 'nicht erkannt'} ({paste.get_status_display()})"
        results.append({"page": name, "title": title, "detail": detail})
    return JsonResponse({"results": results})
