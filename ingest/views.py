import hashlib
import hmac
import json
from urllib.parse import urlparse

from django.conf import settings
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent, User
from accounts.permissions import admin_required, submit_required
from core.models import SiteSettings
from economy.models import PlanetStatus

from .forms import PasteForm
from .models import Paste
from .parsers.base import all_parsers
from .services import process, submit

BOOKMARKLET_SALT = "iudb.ingest.bookmarklet.v1"

def _make_bookmarklet_token(user: User) -> str:
    payload = f"{user.pk}:{hashlib.sha256(user.password.encode()).hexdigest()[:16]}"
    return signing.dumps(payload, salt=BOOKMARKLET_SALT)

def _verify_bookmarklet_token(token: str) -> User | None:
    if not token:
        return None
    try:
        payload = signing.loads(token, salt=BOOKMARKLET_SALT)
        user_id_str, pw_sig = payload.split(":", 1)
        user = User.objects.filter(pk=int(user_id_str), is_active=True).first()
        if user is None:
            return None
        expected_sig = hashlib.sha256(user.password.encode()).hexdigest()[:16]
        if not hmac.compare_digest(pw_sig, expected_sig):
            return None
        return user
    except Exception:
        return None

def _build_bookmarklet_href(endpoint_url: str, token: str, game_url: str) -> str:
    allowed_host = urlparse(game_url or "https://iceuniverse.de").netloc.lower()
    js = (
        "(function(){"
        f"var h={json.dumps(allowed_host)};"
        "if(h && location.hostname.toLowerCase().indexOf(h)===-1){"
        "alert('Bitte dieses Lesezeichen direkt im offenen Spiel-Tab (" + h + ") anklicken.');return;"
        "}"
        "var t=(document.body&&document.body.innerText)||'';"
        "if(!t.trim()){alert('Kein Text auf dieser Seite gefunden.');return;}"
        f"fetch({json.dumps(endpoint_url)},{{"
        "method:'POST',"
        "headers:{'Content-Type':'application/json'},"
        f"body:JSON.stringify({{token:{json.dumps(token)},text:t,url:location.href}})"
        "})"
        ".then(function(r){return r.json().then(function(d){return {ok:r.ok,data:d};});})"
        ".then(function(res){alert(res.data.message||(res.ok?'Gesendet!':'Fehler beim Senden.'));})"
        ".catch(function(){alert('Verbindung zur iudb fehlgeschlagen.');});"
        "})();"
    )
    return "javascript:" + js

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

    submit_mode = (request.POST.get("submit_mode") or "manual").strip()

    if request.method == "POST" and submit_mode == "clipboard":
        if not site_cfg.allow_ingest_clipboard:
            raise PermissionDenied("Direktes Auswerten aus der Zwischenablage ist deaktiviert.")
        clip_text = request.POST.get("clipboard_text") or ""
        if not clip_text.strip():
            messages.error(request, "Die Zwischenablage war leer.")
            return redirect("paste_new")
        if len(clip_text) > settings.IUDB_MAX_PASTE_CHARS:
            messages.error(request, "Der Text aus der Zwischenablage ist zu lang.")
            return redirect("paste_new")
        result = submit(clip_text, target_user, source="Zwischenablage (direkt)")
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

    form = PasteForm(request.POST or None, request.FILES or None)
    if request.method == "POST":
        if not site_cfg.allow_ingest_manual:
            raise PermissionDenied("Manuelles Einfügen ist derzeit deaktiviert.")
        if form.is_valid():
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

    bookmarklet_href = ""
    if site_cfg.allow_ingest_bookmarklet:
        endpoint_url = request.build_absolute_uri(reverse("bookmarklet_submit"))
        token = _make_bookmarklet_token(request.user)
        bookmarklet_href = _build_bookmarklet_href(endpoint_url, token, site_cfg.game_url)

    return render(
        request,
        "ingest/paste_form.html",
        {
            "form": form,
            "parsers": all_parsers(),
            "missing_economy_planet": _missing_economy_planet(target_user),
            "is_admin": is_admin,
            "target_users": target_users,
            "selected_target_user": target_user,
            "site_cfg": site_cfg,
            "bookmarklet_href": bookmarklet_href,
        },
    )

@csrf_exempt
def bookmarklet_submit(request):
    site_cfg = SiteSettings.load()
    origin = request.headers.get("Origin", "")
    game_origin = f"{urlparse(site_cfg.game_url).scheme}://{urlparse(site_cfg.game_url).netloc}"

    def cors_json(payload: dict, status: int = 200) -> JsonResponse:
        resp = JsonResponse(payload, status=status)
        if origin and (origin == game_origin or urlparse(site_cfg.game_url).netloc in origin):
            resp["Access-Control-Allow-Origin"] = origin
            resp["Access-Control-Allow-Methods"] = "POST, OPTIONS"
            resp["Access-Control-Allow-Headers"] = "Content-Type"
        return resp

    if request.method == "OPTIONS":
        return cors_json({})
    if request.method != "POST":
        return cors_json({"message": "Nur POST erlaubt."}, status=405)
    if not site_cfg.allow_ingest_bookmarklet:
        return cors_json({"message": "Bookmarklet-Import ist vom Admin deaktiviert."}, status=403)

    try:
        data = json.loads(request.body.decode("utf-8"))
    except Exception:
        return cors_json({"message": "Ungültige Anfrage."}, status=400)

    user = _verify_bookmarklet_token(data.get("token", ""))
    if user is None or not user.can_submit:
        return cors_json({"message": "Ungültiges Lesezeichen-Token. Bitte Lesezeichen in der iudb neu ziehen."}, status=403)

    text = data.get("text") or ""
    if not text.strip():
        return cors_json({"message": "Kein Text übermittelt."}, status=400)
    if len(text) > settings.IUDB_MAX_PASTE_CHARS:
        return cors_json({"message": "Der übermittelte Text ist zu lang."}, status=400)

    result = submit(text, user, source="Bookmarklet")
    if not result.already_known:
        AuditEvent.log(
            request,
            "paste.submitted",
            f"Text #{result.paste.pk} per Bookmarklet: {result.paste.parser_key or 'nicht erkannt'}"[:250],
            user=user,
        )
    status_label = result.paste.get_status_display()
    parser_label = result.paste.parser_key or "nicht erkannt"
    return cors_json({"message": f"iudb: #{result.paste.pk} ({parser_label} – {status_label})"})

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

