import threading
import time
from datetime import date

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.forms import SetPasswordForm
from django.core.exceptions import PermissionDenied
from django.db import close_old_connections, transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.models import SiteSettings
from ingest.models import Paste
from ingest.services import process

from .choices_config import (
    LEGACY_PLAYSTYLE_LABELS,
    load_profile_choices,
    normalize_hex,
    resolve_badge,
    save_profile_choices,
)
from .forms import InviteForm, MemberEditForm, ProfileForm, RegisterForm, SiteSettingsForm
from .models import Absence, AuditEvent, Invite, PasswordResetLink, Role, User
from .permissions import admin_required, manager_required, permission_flag_required

RANK_ORDER = {"hp": 0, "hc": 1, "": 3}

_REPARSE_LOCK = threading.Lock()
_REPARSE_STATE = {"running": False, "processed": 0, "total": 0}


def _run_gentle_reparse():
    try:
        close_old_connections()
        pastes = Paste.objects.order_by("pk")
        total = pastes.count()
        with _REPARSE_LOCK:
            _REPARSE_STATE["total"] = total
            _REPARSE_STATE["processed"] = 0
        for index, paste in enumerate(pastes.iterator(chunk_size=100), start=1):
            process(paste)
            with _REPARSE_LOCK:
                _REPARSE_STATE["processed"] = index
            time.sleep(0.05)
    finally:
        close_old_connections()
        with _REPARSE_LOCK:
            _REPARSE_STATE["running"] = False


ROLE_PERMISSION_LABELS = [
    ("can_ingest", "Zugriff auf „Einfügen“"),
    ("can_offers", "Zugriff auf Angebote"),
    ("can_orders", "Zugriff auf Bestellungen"),
    ("can_invite", "Mitglieder einladen"),
    ("can_delete_parses", "Löschen von Parsereinträgen"),
    ("can_manage_absences", "Abwesenheiten pflegen"),
    ("can_view_admin_history", "Administration: Parserhistorie"),
    ("can_view_admin_roles", "Administration: Rechteverwaltung"),
    ("can_view_admin_settings", "Administration: Grundeinstellungen DB"),
    ("can_view_admin_placeholder1", "Administration: Profile und Auswahlmöglichkeiten"),
    ("can_view_admin_placeholder2", "Administration: Rankingauswertung"),
    ("can_edit_member_name", "Mitglieder bearbeiten: Name"),
    ("can_edit_member_role", "Mitglieder bearbeiten: Rolle"),
    ("can_edit_member_rank", "Mitglieder bearbeiten: Rang im Spiel"),
    ("can_edit_member_playstyle", "Mitglieder bearbeiten: Spielstil, Zugeordneter Fleeter und Staatsform"),
    ("can_edit_member_active", "Mitglieder bearbeiten: Konto aktiv"),
    ("can_edit_member_homeplanet", "Mitglieder bearbeiten: Heimatplanet und Sichtweite"),
    ("can_use_start_planner", "Planer: Zielplaner nutzen"),
    ("can_war", "Kriegsfunktionen: Feindesliste und Administration → Krieg"),
    ("can_see_economy", "Grundrecht: Wirtschaft & Produktion sehen"),
]


@login_not_required
def register(request, token):
    invite = Invite.find_valid(token)
    if invite is None:
        return render(request, "accounts/invite_invalid.html", status=410)
    if request.user.is_authenticated:
        messages.info(request, "Du bist bereits angemeldet.")
        return redirect("home")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            invite = Invite.objects.select_for_update().get(pk=invite.pk)
            if not invite.is_valid:
                return render(request, "accounts/invite_invalid.html", status=410)
            user = form.save()
            user.roles.set(invite.roles.all())
            invite.used_by = user
            invite.used_at = timezone.now()
            invite.save(update_fields=["used_by", "used_at"])
            # invited during a round that needs approval: let in right away (the invite comes from a manager)
            from core.rounds import grant_access

            grant_access(user, approved_by=invite.created_by)
        AuditEvent.log(request, "account.registered", f"{user.username} hat sich registriert", user=user)
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, f"Willkommen, {user.username}!")
        return redirect("home")
    return render(request, "accounts/register.html", {"form": form, "invite": invite})


def profile(request):
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        if user.auto_visibility:
            from ingest.services import recalculate_user_visibility

            recalculate_user_visibility(user)
        messages.success(request, "Profil gespeichert.")
        return redirect("profile")
    return render(request, "accounts/profile.html", {"form": form})


def member_list(request):
    today = timezone.localdate()
    show_absence_form = request.GET.get("absence") == "1"

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_absence":
            show_absence_form = True
            if request.user.can_manage_absences:
                target_user = User.objects.filter(pk=request.POST.get("user_id"), is_active=True).first()
            else:
                target_user = request.user
            try:
                start_date = date.fromisoformat((request.POST.get("start_date") or "").strip())
                end_date = date.fromisoformat((request.POST.get("end_date") or "").strip())
            except ValueError:
                start_date = end_date = None

            if target_user is None:
                messages.error(request, "Bitte ein gültiges Mitglied auswählen.")
            elif start_date is None or end_date is None:
                messages.error(request, "Bitte ein gültiges Start- und Enddatum angeben.")
            elif end_date < start_date:
                messages.error(request, "Das Enddatum darf nicht vor dem Startdatum liegen.")
            else:
                absence = Absence.objects.create(
                    user=target_user,
                    start_date=start_date,
                    end_date=end_date,
                    created_by=request.user,
                )
                AuditEvent.log(request, "absence.created", f"Abwesenheit eingetragen: {absence}")
                messages.success(request, f"Abwesenheit für {target_user.username} gespeichert.")
                return redirect("member_list")

        elif action == "delete_absence":
            absence = get_object_or_404(Absence.objects.select_related("user"), pk=request.POST.get("absence_id"))
            if not (request.user.can_manage_absences or absence.user_id == request.user.pk):
                raise PermissionDenied("Keine Berechtigung zum Löschen dieser Abwesenheit.")
            text = str(absence)
            absence.delete()
            AuditEvent.log(request, "absence.deleted", f"Abwesenheit gelöscht: {text}")
            messages.success(request, "Abwesenheit entfernt.")
            return redirect("member_list")

    cfg = load_profile_choices()
    active_absences = Absence.objects.filter(end_date__gte=today).order_by("start_date", "end_date")
    members = list(
        User.objects.select_related("assigned_fleeter")
        .prefetch_related(
            "roles",
            Prefetch("absences", queryset=active_absences, to_attr="current_absences"),
        )
        .all()
    )
    if not request.user.can_manage_members:
        members = [m for m in members if m.is_active]
    members.sort(key=lambda m: (not m.is_active, RANK_ORDER.get(m.game_rank.lower(), 2), m.username.lower()))
    for member in members:
        member.editable = request.user.can_edit_member(member)
        member.can_delete_absence = request.user.can_manage_absences or member.pk == request.user.pk
        member.rank_badge = resolve_badge(member.game_rank, cfg["ranks"])
        member.playstyle_badge = resolve_badge(member.play_style, cfg["playstyles"], LEGACY_PLAYSTYLE_LABELS)
        member.government_badge = resolve_badge(member.government, cfg["governments"])

    selectable_members = [m for m in members if m.is_active] if request.user.can_manage_absences else [request.user]
    context = {
        "members": members,
        "selectable_members": selectable_members,
        "show_absence_form": show_absence_form,
        "today_iso": today.isoformat(),
    }
    return render(request, "accounts/member_list.html", context)


@manager_required
def member_edit(request, pk):
    member = get_object_or_404(User, pk=pk)
    if not request.user.can_edit_member(member):
        raise PermissionDenied("Diesen Eintrag darfst du nicht bearbeiten.")
    form = MemberEditForm(request.POST or None, instance=member, acting_user=request.user)
    if request.method == "POST" and form.is_valid():
        changed = {field: form.cleaned_data[field] for field in form.changed_data if field != "notes"}
        member = form.save(commit=False)
        if "game_rank" in changed:
            member.game_rank_updated_at = timezone.now()
        member.save()
        if "roles" in form.changed_data:
            form.save_m2m()

        if member.auto_visibility:
            from ingest.services import recalculate_user_visibility

            recalculate_user_visibility(member)
        if changed:
            AuditEvent.log(request, "member.changed", f"{member.username} geändert", data=changed)
        messages.success(request, f"{member.username} gespeichert.")
        return redirect("member_list")
    # a password link just made for this member, shown once
    shown = request.session.get("password_link")
    password_link = None
    if shown and shown.get("pk") == member.pk:
        password_link = shown
        del request.session["password_link"]
    return render(
        request, "accounts/member_edit.html", {"form": form, "member": member, "password_link": password_link}
    )


@admin_required
@require_POST
def member_password_link(request, pk):
    """One-time link for a member who forgot the password (user, 2026-12-28): made by an admin, valid for a day,
    shown once; the member sets a new password with it. Admins only: whoever has the link gets into the account."""
    member = get_object_or_404(User, pk=pk)
    if not member.is_active:
        messages.error(request, f"{member.username} ist gesperrt. Erst entsperren, dann einen Link erzeugen.")
        return redirect("member_edit", pk=member.pk)
    link, token = PasswordResetLink.create(user=member, created_by=request.user)
    url = request.build_absolute_uri(reverse("password_reset_link", args=[token]))
    AuditEvent.log(
        request,
        "password.link_created",
        f"Passwort-Link für {member.username} erzeugt",
        data={"member": member.username},
    )
    request.session["password_link"] = {
        "pk": member.pk,
        "url": url,
        "until": timezone.localtime(link.expires_at).strftime("%d.%m.%Y %H:%M"),
    }
    return redirect("member_edit", pk=member.pk)


@login_not_required
def password_reset_link(request, token):
    """The member sets a new password with the one-time link. Used once; also lifts a lockout after wrong passwords."""
    link = PasswordResetLink.find_valid(token)
    if link is None:
        return render(request, "accounts/password_link_invalid.html", status=410)
    if request.user.is_authenticated and request.user != link.user:
        messages.info(request, "Du bist mit einem anderen Konto angemeldet. Erst abmelden, dann den Link öffnen.")
        return redirect("home")
    form = SetPasswordForm(link.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            link = PasswordResetLink.objects.select_for_update().select_related("user").get(pk=link.pk)
            if not link.is_valid:
                return render(request, "accounts/password_link_invalid.html", status=410)
            form.save()
            link.used_at = timezone.now()
            link.save(update_fields=["used_at"])
        try:
            from axes.utils import reset

            reset(username=link.user.username)  # a lockout after wrong passwords ends with the new one
        except Exception:  # noqa: BLE001 - unlocking is a convenience, the password is set anyway
            pass
        AuditEvent.log(
            request,
            "password.reset",
            f"{link.user.username} hat ein neues Passwort gesetzt (Einmal-Link)",
            user=link.user,
        )
        messages.success(request, "Neues Passwort gespeichert. Du kannst dich jetzt anmelden.")
        return redirect("login")
    return render(request, "accounts/password_link.html", {"form": form, "member": link.user, "link": link})


@permission_flag_required("can_invite")
def invite_list(request):
    form = InviteForm(request.POST or None, acting_user=request.user)
    new_link = None
    if request.method == "POST" and form.is_valid():
        invite, token = Invite.create(
            created_by=request.user,
            roles=form.cleaned_data["roles"],
            note=form.cleaned_data["note"],
            days=form.cleaned_data["days"],
        )
        new_link = request.build_absolute_uri(reverse("register", args=[token]))
        AuditEvent.log(request, "invite.created", f"Einladung erstellt: {invite}")
        form = InviteForm(acting_user=request.user)
    invites = Invite.objects.select_related("created_by", "used_by").prefetch_related("roles")[:100]
    return render(request, "accounts/invite_list.html", {"form": form, "invites": invites, "new_link": new_link})


@permission_flag_required("can_invite")
@require_POST
def invite_revoke(request, pk):
    invite = get_object_or_404(Invite, pk=pk)
    if invite.roles.filter(is_admin=True).exists() and not request.user.is_alliance_admin:
        raise PermissionDenied("Admin-Einladungen kann nur ein Admin widerrufen.")
    if invite.is_valid:
        invite.revoked = True
        invite.save(update_fields=["revoked"])
        AuditEvent.log(request, "invite.revoked", f"Einladung widerrufen: {invite}")
        messages.success(request, "Einladung widerrufen.")
    return redirect("invite_list")


@admin_required
def audit_log(request):
    events = AuditEvent.objects.select_related("user")[:300]
    return render(request, "accounts/audit_log.html", {"events": events})


ADMIN_PAGES = [
    ("can_view_admin_history", "admin_parser_history"),
    ("can_view_admin_roles", "admin_roles"),
    ("can_view_admin_settings", "admin_db_settings"),
    ("can_view_admin_placeholder1", "admin_placeholder1"),
    ("can_view_admin_placeholder2", "ranking_settings"),
    ("can_war", "war_settings"),
]


def admin_index(request):
    """Leitet zum ersten freigegebenen Untermenü der Administration weiter."""
    if not request.user.can_view_admin_nav:
        raise PermissionDenied("Kein Zugriff auf die Administration.")
    for flag, url_name in ADMIN_PAGES:
        if request.user.has_perm_flag(flag):
            return redirect(url_name)
    raise PermissionDenied("Kein Untermenü freigegeben.")


def _matches_paste_filters(paste, status_filter, f_index, f_text, f_source, f_status, f_user, f_date):
    if status_filter == "error" and not paste.has_error:
        return False
    if status_filter == "warning" and not paste.has_warning:
        return False
    if f_index and f_index not in str(paste.pk):
        return False
    if f_text:
        row_text = f"{paste.parser_key or 'rohtext'} {paste.preview}".lower()
        if f_text not in row_text:
            return False
    if f_source and f_source not in (paste.source or "").lower():
        return False
    if f_status:
        status_parts = [paste.get_status_display().lower()]
        if paste.has_error:
            status_parts.append("fehler")
        if paste.has_warning:
            status_parts.append("warnung")
        if f_status not in " ".join(status_parts):
            return False
    if f_user:
        username = (paste.submitted_by.username if paste.submitted_by else "?").lower()
        if f_user not in username:
            return False
    if f_date:
        local_dt = timezone.localtime(paste.submitted_at).strftime("%d.%m.%Y %H:%M")
        if f_date not in local_dt:
            return False
    return True


HISTORY_SORTS = {"id": "id", "source": "source", "user": "submitted_by__username", "submitted_at": "submitted_at"}
HISTORY_FILTERS = ("f_index", "f_text", "f_source", "f_status", "f_user", "f_date")


@permission_flag_required("can_view_admin_history")
def admin_parser_history(request):
    settings_obj = SiteSettings.load()
    limit = settings_obj.parser_history_limit
    sort = request.GET.get("sort", "-id")
    key = sort.removeprefix("-")
    order_field = ("-" if sort.startswith("-") else "") + HISTORY_SORTS[key] if key in HISTORY_SORTS else "-id"
    status_filter = request.GET.get("filter", "")
    f_index, f_text, f_source, f_status, f_user, f_date = (
        request.GET.get(name, "").strip().lower() for name in HISTORY_FILTERS
    )
    f_index = f_index.lstrip("#")

    recent_ids = list(Paste.objects.order_by("-id").values_list("id", flat=True)[:limit])
    pastes = list(Paste.objects.filter(id__in=recent_ids).select_related("submitted_by").order_by(order_field))
    pastes = [
        p
        for p in pastes
        if _matches_paste_filters(p, status_filter, f_index, f_text, f_source, f_status, f_user, f_date)
    ]
    with _REPARSE_LOCK:
        reparse_state = dict(_REPARSE_STATE)
    context = {
        "pastes": pastes,
        "current_sort": sort,
        "current_filter": status_filter,
        "limit": limit,
        "can_delete_parses": request.user.has_perm_flag("can_delete_parses"),
        "is_admin": request.user.is_alliance_admin,
        "reparse_state": reparse_state,
        "filters": {name: request.GET.get(name, "") for name in HISTORY_FILTERS},
    }
    if request.headers.get("HX-Request"):
        return render(request, "accounts/_admin_parser_history_rows.html", context)
    return render(request, "accounts/admin_parser_history.html", context)


@admin_required
@require_POST
def admin_parser_reparse_all(request):
    with _REPARSE_LOCK:
        if _REPARSE_STATE["running"]:
            messages.info(
                request,
                f"Neu-Parsen läuft bereits ({_REPARSE_STATE['processed']}/{_REPARSE_STATE['total']}).",
            )
            return redirect("admin_parser_history")
        _REPARSE_STATE["running"] = True
        _REPARSE_STATE["processed"] = 0
        _REPARSE_STATE["total"] = 0
    AuditEvent.log(request, "paste.reparse_all", "Schonendes Neu-Parsen aller Einträge gestartet")
    thread = threading.Thread(target=_run_gentle_reparse, daemon=True)
    thread.start()
    messages.success(request, "Schonendes Neu-Parsen wurde im Hintergrund gestartet.")
    return redirect("admin_parser_history")


@permission_flag_required("can_delete_parses")
@require_POST
def admin_parser_delete(request, pk):
    paste = get_object_or_404(Paste, pk=pk)
    paste_id = paste.pk
    paste.delete()
    AuditEvent.log(request, "paste.deleted", f"Parsereintrag #{paste_id} gelöscht")
    messages.success(request, f"Parsereintrag #{paste_id} gelöscht.")
    return redirect("admin_parser_history")


@permission_flag_required("can_view_admin_roles")
def admin_roles(request):
    roles = list(Role.objects.all().order_by("sort_order", "id"))
    if request.method == "POST":
        with transaction.atomic():
            for role in roles:
                if not role.is_admin:
                    new_name = request.POST.get(f"name_{role.pk}", "").strip()
                    if new_name:
                        role.name = new_name[:50]
                    for field in Role.ALL_PERM_FIELDS:
                        setattr(role, field, bool(request.POST.get(f"{field}_{role.pk}")))
                role.save()
        AuditEvent.log(request, "roles.updated", "Rechteverwaltung aktualisiert")
        messages.success(request, "Rollen und Rechte gespeichert.")
        return redirect("admin_roles")

    permission_rows = []
    for field, label in ROLE_PERMISSION_LABELS:
        cells = [
            {
                "role_id": role.pk,
                "checked": True if role.is_admin else getattr(role, field),
                "disabled": role.is_admin,
            }
            for role in roles
        ]
        permission_rows.append({"field": field, "label": label, "cells": cells})

    return render(
        request,
        "accounts/admin_roles.html",
        {"roles": roles, "permission_rows": permission_rows},
    )


@permission_flag_required("can_view_admin_settings")
def admin_db_settings(request):
    settings_obj = SiteSettings.load()
    form = SiteSettingsForm(request.POST or None, instance=settings_obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        AuditEvent.log(request, "settings.updated", "Grundeinstellungen DB aktualisiert")
        messages.success(request, "Grundeinstellungen gespeichert.")
        return redirect("admin_db_settings")
    steps = [
        {"n": 1, "color": form["parser_age_color_1"], "hours": form["parser_age_hours_1"]},
        {"n": 2, "color": form["parser_age_color_2"], "hours": form["parser_age_hours_2"]},
        {"n": 3, "color": form["parser_age_color_3"], "hours": None},
    ]
    return render(request, "accounts/admin_db_settings.html", {"form": form, "parser_age_steps": steps})


def _rename_user_values(items, old_labels, defaults, field, legacy=False):
    """Members keep their choice when a label is renamed: move old and default labels at the same index."""
    active = {x["label"].lower() for x in items}
    for idx, item in enumerate(items):
        candidates = set()
        if idx < len(old_labels) and old_labels[idx]:
            candidates.add(old_labels[idx])
        if idx < len(defaults) and defaults[idx]["label"].lower() not in active:
            candidates.add(defaults[idx]["label"])
        if legacy:
            for old_val in list(candidates):
                for legacy_key, legacy_label in LEGACY_PLAYSTYLE_LABELS.items():
                    if legacy_label.lower() == old_val.lower():
                        candidates.add(legacy_key)
        for old_val in candidates:
            if old_val != item["label"]:
                User.objects.filter(**{f"{field}__iexact": old_val}).update(**{field: item["label"]})


@permission_flag_required("can_view_admin_placeholder1")
def admin_placeholder1(request):
    from .choices_config import DEFAULT_PLAYSTYLES, DEFAULT_RANKS

    choices = load_profile_choices()
    if request.method == "POST":
        action = request.POST.get("action", "save")
        old_ranks = [item["label"] for item in choices["ranks"]]
        old_playstyles = [item["label"] for item in choices["playstyles"]]
        for key in ("ranks", "playstyles"):
            try:
                target_count = max(0, min(50, int(request.POST.get(f"count_{key}", len(choices[key])))))
            except (TypeError, ValueError):
                target_count = len(choices[key])
            updated_list = []
            for idx in range(target_count):
                label = (request.POST.get(f"{key}_label_{idx}") or "").strip()[:20]
                text_color = normalize_hex(request.POST.get(f"{key}_text_{idx}", ""), "#ffffff")
                bg_color = normalize_hex(request.POST.get(f"{key}_bg_{idx}", ""), "#2563eb")
                if action == "resize" or label:
                    updated_list.append({"label": label, "text_color": text_color, "bg_color": bg_color})
            choices[key] = updated_list

        for idx, gov in enumerate(choices["governments"]):
            gov["text_color"] = normalize_hex(request.POST.get(f"gov_text_{idx}", ""), gov["text_color"])
            gov["bg_color"] = normalize_hex(request.POST.get(f"gov_bg_{idx}", ""), gov["bg_color"])

        if action == "save":
            _rename_user_values(choices["ranks"], old_ranks, DEFAULT_RANKS, "game_rank")
            _rename_user_values(choices["playstyles"], old_playstyles, DEFAULT_PLAYSTYLES, "play_style", legacy=True)

            save_profile_choices(request, choices)
            messages.success(request, "Auswahlmöglichkeiten und Farben gespeichert.")
            return redirect("admin_placeholder1")

    return render(
        request,
        "accounts/admin_placeholder.html",
        {
            "title": "Profile und Auswahlmöglichkeiten",
            "ranks": choices["ranks"],
            "playstyles": choices["playstyles"],
            "governments": choices["governments"],
        },
    )
