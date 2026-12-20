from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import submit_required
from core.models import SiteSettings

from .forms import DoneForm, FreeHelpForm, SitterOrderForm, SitterSettingsForm
from .models import SitterEvent, SitterOrder, SitterSettings, sitter_ranking

UPCOMING_HOURS = 12  # how far ahead "kommende Aufträge" look, as in iwdb
RANKING_DAYS = 30


def sitting_enabled(view):
    """The page is a preparation: hidden unless the admin switches it on (admins always see it)."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not SiteSettings.load().show_sitting and not request.user.is_alliance_admin:
            raise Http404("Die Seite „Sitten“ ist ausgeblendet.")
        return view(request, *args, **kwargs)

    return wrapper


def _settings_by_user(user_ids):
    return {s.user_id: s for s in SitterSettings.objects.filter(user_id__in=set(user_ids))}


def _may_sit(user) -> bool:
    if not user.can_submit:
        return False
    settings = SitterSettings.objects.filter(user=user).first()
    return settings is not None and settings.rules_accepted_at is not None


@sitting_enabled
def sitting_list(request):
    now = timezone.now()
    orders = list(SitterOrder.objects.open().select_related("owner", "item"))
    notes = _settings_by_user(order.owner_id for order in orders)
    for order in orders:
        order.owner_settings = notes.get(order.owner_id)
    standing = [o for o in orders if o.is_standing]
    due = [o for o in orders if not o.is_standing and (o.due is None or o.due <= now)]
    horizon = now + timedelta(hours=UPCOMING_HOURS)
    upcoming = [o for o in orders if not o.is_standing and o.due and now < o.due <= horizon]
    later = sum(1 for o in orders if not o.is_standing and o.due and o.due > horizon)

    rows = sitter_ranking(since=now - timedelta(days=RANKING_DAYS))[:10]
    users = get_user_model().objects.in_bulk([row[0] for row in rows])
    ranking = [
        {"user": users[uid], "done": done, "free": free, "points": points}
        for uid, done, free, points in rows
        if uid in users
    ]
    show_access = request.user.can_submit  # guests are read-only and see no access notes
    accesses = []
    if show_access:
        accesses = (
            SitterSettings.objects.filter(allow_sitting=True, user__is_active=True)
            .exclude(access_note="")
            .select_related("user")
            .order_by("user__username")
        )
    context = {
        "standing": standing,
        "due": due,
        "upcoming": upcoming,
        "later": later,
        "upcoming_hours": UPCOMING_HOURS,
        "ranking": ranking,
        "ranking_days": RANKING_DAYS,
        "may_sit": _may_sit(request.user),
        "show_access": show_access,
        "accesses": accesses,
        "done_form": DoneForm(),
        "free_form": FreeHelpForm(acting_user=request.user) if request.user.can_submit else None,
        "hidden": not SiteSettings.load().show_sitting,
    }
    return render(request, "sitting/list.html", context)


@sitting_enabled
def my_orders(request):
    form = None
    if request.user.can_submit:
        form = SitterOrderForm(request.POST or None, acting_user=request.user)
        if request.method == "POST" and form.is_valid():
            order = form.save()
            AuditEvent.log(request, "sitting.order_created", f"Sitterauftrag #{order.pk} für {order.owner}")
            messages.success(request, f"Sitterauftrag #{order.pk} angelegt.")
            return redirect("sitting_mine")
    mine = SitterOrder.objects.filter(owner=request.user).select_related("item", "done_by")
    context = {
        "form": form,
        "open_orders": mine.filter(done_at__isnull=True),
        "done_orders": mine.filter(done_at__isnull=False).order_by("-done_at")[:20],
    }
    return render(request, "sitting/mine.html", context)


@sitting_enabled
@require_POST
@submit_required
def order_done(request, pk):
    order = get_object_or_404(SitterOrder.objects.select_related("owner"), pk=pk)
    form = DoneForm(request.POST)
    text = form.cleaned_data["text"].strip() if form.is_valid() else ""
    if order.done_at is not None:
        messages.info(request, f"Sitterauftrag #{order.pk} ist schon erledigt.")
        return redirect("sitting_list")
    if order.owner_id == request.user.pk:
        order.done_at, order.done_by = timezone.now(), request.user
        order.save(update_fields=["done_at", "done_by"])
        messages.success(request, f"Eigener Sitterauftrag #{order.pk} abgeschlossen.")
        return redirect("sitting_list")
    if not _may_sit(request.user):
        messages.error(request, "Bitte zuerst die Sitterrichtlinien in den Sitter-Einstellungen annehmen.")
        return redirect("sitting_settings")
    with transaction.atomic():
        if order.is_standing:
            # standing orders stay open; each help counts like help without an order
            SitterEvent.objects.create(
                sitter=request.user, owner=order.owner, order=order, action=SitterEvent.Action.FREE, text=text
            )
            messages.success(request, f"Danke! Hilfe beim Dauerauftrag von {order.owner} eingetragen.")
        else:
            order.done_at, order.done_by = timezone.now(), request.user
            order.save(update_fields=["done_at", "done_by"])
            SitterEvent.objects.create(
                sitter=request.user, owner=order.owner, order=order, action=SitterEvent.Action.DONE, text=text
            )
            messages.success(request, f"Sitterauftrag #{order.pk} von {order.owner} als erledigt eingetragen.")
    return redirect("sitting_list")


@sitting_enabled
@require_POST
@submit_required
def free_help(request):
    form = FreeHelpForm(request.POST, acting_user=request.user)
    if not _may_sit(request.user):
        messages.error(request, "Bitte zuerst die Sitterrichtlinien in den Sitter-Einstellungen annehmen.")
        return redirect("sitting_settings")
    if not form.is_valid():
        messages.error(request, "Bitte Mitglied und eine kurze Beschreibung angeben.")
        return redirect("sitting_list")
    owner = form.cleaned_data["owner"]
    settings = SitterSettings.objects.filter(user=owner).first()
    if settings is not None and not settings.allow_sitting:
        messages.error(request, f"{owner} möchte nur über eigene Sitteraufträge gesittet werden.")
        return redirect("sitting_list")
    SitterEvent.objects.create(
        sitter=request.user, owner=owner, action=SitterEvent.Action.FREE, text=form.cleaned_data["text"].strip()
    )
    messages.success(request, f"Hilfe bei {owner} eingetragen.")
    return redirect("sitting_list")


@sitting_enabled
@require_POST
@submit_required
def order_delete(request, pk):
    order = get_object_or_404(SitterOrder.objects.select_related("owner"), pk=pk)
    if not order.can_edit(request.user):
        messages.error(request, "Nur eigene Sitteraufträge oder als Admin.")
        return redirect("sitting_list")
    text = str(order)
    order.delete()
    AuditEvent.log(request, "sitting.order_deleted", f"Sitterauftrag {text} gelöscht")
    messages.success(request, "Sitterauftrag gelöscht.")
    return redirect("sitting_list" if request.POST.get("next") == "list" else "sitting_mine")


@sitting_enabled
def history(request):
    events = SitterEvent.objects.select_related("sitter", "owner", "order")
    show_all = request.user.can_manage_members and request.GET.get("alle") == "1"
    if not show_all:
        events = events.filter(Q(sitter=request.user) | Q(owner=request.user))
    page = Paginator(events, 50).get_page(request.GET.get("page"))
    return render(request, "sitting/history.html", {"page": page, "show_all": show_all})


@sitting_enabled
def sitter_settings(request):
    if request.method == "POST" and not request.user.can_submit:
        raise PermissionDenied("Gäste können nur lesen.")
    settings = SitterSettings.for_user(request.user)
    form = SitterSettingsForm(request.POST or None, instance=settings)
    if request.method == "POST" and form.is_valid():
        settings = form.save(commit=False)
        accepted = form.cleaned_data["accept_rules"]
        if accepted and settings.rules_accepted_at is None:
            settings.rules_accepted_at = timezone.now()
        elif not accepted:
            settings.rules_accepted_at = None
        settings.save()
        messages.success(request, "Sitter-Einstellungen gespeichert.")
        return redirect("sitting_settings")
    return render(request, "sitting/settings.html", {"form": form, "settings": settings})
