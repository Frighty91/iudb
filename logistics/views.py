import json
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Prefetch, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import economy_required, permission_flag_required
from core.models import SiteSettings
from ingest.parsers.util import parse_coords
from techtree.models import Resource

from .forms import DeliveryForm, OfferClaimForm, OfferForm, OrderFilterForm, OrderForm
from .models import Delivery, Offer, OfferClaim, OfferLine, Order, OrderLine, Transfer, TransferItem

orders_required = permission_flag_required("can_orders", "Du hast keine Berechtigung für Bestellungen.")
offers_required = permission_flag_required("can_offers", "Du hast keine Berechtigung für Angebote.")

TRANSFER_PERIODS = [("7", "7 Tage"), ("30", "30 Tage"), ("90", "90 Tage"), ("all", "alle")]

RANKING_RESOURCES = ["eisen", "stahl", "vv4a", "chemie", "eis", "wasser", "energie", "credits"]
DEFAULT_WEIGHTS = {
    "eisen": 1.0,
    "stahl": 2.0,
    "vv4a": 5.0,
    "chemie": 3.0,
    "eis": 2.0,
    "wasser": 2.0,
    "energie": 0.5,
    "credits": 1.0,
}

def _lines_prefetch():
    return Prefetch("lines", queryset=OrderLine.objects.with_delivered().select_related("resource", "ship"))

@orders_required
def order_list(request):
    Order.spawn_due_recurring()
    form = OrderFilterForm(request.GET or None)
    status, mine = "open", False
    if form.is_valid():
        status = form.cleaned_data["status"] or "open"
        mine = form.cleaned_data["mine"]
    orders = Order.objects.select_related("requester").prefetch_related(_lines_prefetch())
    if status != "all":
        orders = orders.filter(status=status)
    if status != "open":
        orders = orders.order_by("-created_at")
    if mine:
        orders = orders.filter(requester=request.user)
    page = Paginator(orders, 50).get_page(request.GET.get("page"))
    context = {"form": form, "page": page, "status": status, "mine": mine}
    return render(request, "logistics/order_list.html", context)

@orders_required
def order_create(request):
    limit = SiteSettings.load().max_orders_per_user
    open_count = Order.objects.filter(requester=request.user, status=Order.Status.OPEN).count()
    if open_count >= limit:
        messages.error(request, f"Du hast bereits die maximale Anzahl von {limit} offenen Bestellungen erreicht.")
        return redirect("order_list")

    initial = {}
    home = parse_coords(request.user.home_planet)
    if home:
        initial["target"] = "{}:{}:{}".format(*home)
    form = OrderForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        galaxy, system, position = form.cleaned_data["target"]
        is_recurring = bool(form.cleaned_data.get("is_recurring"))
        interval_days = form.cleaned_data.get("interval_days") if is_recurring else None
        next_run_at = (timezone.now() + timedelta(days=interval_days)) if is_recurring and interval_days else None
        with transaction.atomic():
            order = Order.objects.create(
                requester=request.user,
                galaxy=galaxy,
                system=system,
                position=position,
                priority=form.cleaned_data["priority"],
                purpose=form.cleaned_data["purpose"],
                note=form.cleaned_data["note"],
                is_recurring=is_recurring,
                interval_days=interval_days,
                next_run_at=next_run_at,
            )
            OrderLine.objects.bulk_create(
                OrderLine(order=order, resource=resource, ship=ship, quantity=quantity)
                for resource, ship, quantity in form.items()
            )
        AuditEvent.log(request, "order.created", f"Bestellung #{order.pk} an {order.coords}")
        messages.success(request, f"Bestellung #{order.pk} angelegt.")
        return redirect(order)
    return render(request, "logistics/order_form.html", {"form": form})

@orders_required
def order_edit(request, pk):
    order = get_object_or_404(Order.objects.select_related("requester"), pk=pk)
    if not order.can_close(request.user):
        messages.error(request, "Nur die eigene Bestellung oder als Admin.")
        return redirect(order)
    if not order.is_open:
        messages.error(request, "Nur offene Bestellungen lassen sich bearbeiten. Öffne sie vorher wieder.")
        return redirect(order)
    lines = list(OrderLine.objects.with_delivered().filter(order=order))
    initial = {
        "target": order.coords,
        "priority": order.priority,
        "purpose": order.purpose,
        "note": order.note,
        "is_recurring": order.is_recurring,
        "interval_days": order.interval_days or 7,
    }
    form = OrderForm(request.POST or None, initial=initial, lines=lines)
    if request.method == "POST" and form.is_valid():
        order.galaxy, order.system, order.position = form.cleaned_data["target"]
        order.priority = form.cleaned_data["priority"]
        order.purpose = form.cleaned_data["purpose"]
        order.note = form.cleaned_data["note"]
        is_recurring = bool(form.cleaned_data.get("is_recurring"))
        interval_days = form.cleaned_data.get("interval_days") if is_recurring else None
        order.is_recurring = is_recurring
        order.interval_days = interval_days
        if is_recurring and interval_days:
            if not order.next_run_at:
                order.next_run_at = timezone.now() + timedelta(days=interval_days)
        else:
            order.next_run_at = None
        wanted = {(r.pk if r else None, s.pk if s else None): (r, s, q) for r, s, q in form.items()}
        with transaction.atomic():
            order.save(
                update_fields=[
                    "galaxy",
                    "system",
                    "position",
                    "priority",
                    "purpose",
                    "note",
                    "is_recurring",
                    "interval_days",
                    "next_run_at",
                ]
            )

            for line in lines:
                key = (line.resource_id, line.ship_id)
                if key not in wanted:
                    line.delete()
                    continue
                quantity = wanted.pop(key)[2]
                if line.quantity != quantity:
                    line.quantity = quantity
                    line.save(update_fields=["quantity"])
            OrderLine.objects.bulk_create(
                OrderLine(order=order, resource=resource, ship=ship, quantity=quantity)
                for resource, ship, quantity in wanted.values()
            )
            order.refresh_status()
        AuditEvent.log(request, "order.edited", f"Bestellung #{order.pk} von {order.requester} bearbeitet")
        messages.success(request, f"Bestellung #{order.pk} gespeichert.")
        if order.status == Order.Status.DONE:
            messages.success(request, f"Bestellung #{order.pk} ist damit vollständig geliefert.")
        return redirect(order)
    return render(request, "logistics/order_form.html", {"form": form, "order": order})

@orders_required
def order_detail(request, pk):
    order = get_object_or_404(
        Order.objects.select_related("requester", "closed_by").prefetch_related(_lines_prefetch()), pk=pk
    )
    lines = list(order.lines.all())
    deliveries = Delivery.objects.filter(line__order=order).select_related("supplier", "line__resource", "line__ship")
    context = {
        "order": order,
        "lines": lines,
        "deliveries": deliveries,
        "delivery_form": DeliveryForm(lines=lines) if order.is_open and request.user.can_see_orders else None,
        "can_close": order.can_close(request.user),
    }
    return render(request, "logistics/order_detail.html", context)

@require_POST
@orders_required
def delivery_create(request, pk):
    with transaction.atomic():
        order = get_object_or_404(Order.objects.select_for_update(), pk=pk)
        if not order.is_open:
            messages.error(request, "Die Bestellung ist nicht mehr offen.")
            return redirect(order)
        lines = list(OrderLine.objects.with_delivered().filter(order=order).select_related("resource", "ship"))
        form = DeliveryForm(request.POST, lines=lines)
        if not form.is_valid():
            for error in form.non_field_errors():
                messages.error(request, error)
            for name, errors in form.errors.items():
                if name != "__all__":
                    messages.error(request, f"{form.fields[name].label}: {' '.join(errors)}")
            return redirect(order)
        items = form.items()
        Delivery.objects.bulk_create(
            Delivery(line=line, supplier=request.user, quantity=quantity) for line, quantity in items
        )
        order.refresh_status()
    summary = ", ".join(f"{quantity} {line.item}" for line, quantity in items)
    AuditEvent.log(request, "order.delivery", f"Lieferung zu Bestellung #{order.pk}: {summary}")
    messages.success(request, f"Lieferung eingetragen: {summary}.")
    if order.status == Order.Status.DONE:
        messages.success(request, f"Bestellung #{order.pk} ist vollständig geliefert.")
    return redirect(order)

@require_POST
@orders_required
def delivery_delete(request, pk):
    delivery = get_object_or_404(Delivery.objects.select_related("line__order", "line__resource", "line__ship"), pk=pk)
    order = delivery.line.order
    if not delivery.can_delete(request.user):
        messages.error(request, "Nur eigene Lieferungen oder als Admin.")
        return redirect(order)
    if order.status == Order.Status.CANCELLED:
        messages.error(request, "Die Bestellung ist storniert.")
        return redirect(order)
    text = str(delivery)
    with transaction.atomic():
        delivery.delete()
        order.refresh_status()
    AuditEvent.log(request, "order.delivery_deleted", f"Lieferung zu Bestellung #{order.pk} gelöscht: {text}")
    messages.success(request, "Lieferung gelöscht.")
    return redirect(order)

def _close(request, pk, status, verb):
    order = get_object_or_404(Order.objects.select_related("requester"), pk=pk)
    if not order.can_close(request.user):
        messages.error(request, "Nur die eigene Bestellung oder als Admin.")
    elif not order.is_open:
        messages.error(request, "Die Bestellung ist nicht mehr offen.")
    else:
        order.status, order.closed_at, order.closed_by = status, timezone.now(), request.user
        order.save(update_fields=["status", "closed_at", "closed_by"])
        AuditEvent.log(request, f"order.{status}", f"Bestellung #{order.pk} von {order.requester} {verb}")
        messages.success(request, f"Bestellung #{order.pk} {verb}.")
    return redirect(order)

@require_POST
@orders_required
def order_close(request, pk):
    return _close(request, pk, Order.Status.DONE, "als erledigt markiert")

@require_POST
@orders_required
def order_cancel(request, pk):
    return _close(request, pk, Order.Status.CANCELLED, "storniert")

@require_POST
@orders_required
def order_reopen(request, pk):
    order = get_object_or_404(Order.objects.select_related("requester"), pk=pk)
    if not order.can_close(request.user):
        messages.error(request, "Nur die eigene Bestellung oder als Admin.")
    elif order.is_open:
        messages.error(request, "Die Bestellung ist schon offen.")
    else:
        limit = SiteSettings.load().max_orders_per_user
        open_count = Order.objects.filter(requester=order.requester, status=Order.Status.OPEN).count()
        if open_count >= limit:
            messages.error(request, f"Maximale Anzahl von {limit} offenen Bestellungen erreicht.")
            return redirect(order)
        order.status, order.closed_at, order.closed_by = Order.Status.OPEN, None, None
        order.save(update_fields=["status", "closed_at", "closed_by"])
        order.refresh_status()
        if order.is_open:
            AuditEvent.log(request, "order.reopened", f"Bestellung #{order.pk} von {order.requester} wieder geöffnet")
            messages.success(request, f"Bestellung #{order.pk} ist wieder offen.")
        else:
            messages.info(request, f"Bestellung #{order.pk} ist schon vollständig geliefert.")
    return redirect(order)

def _pivot(items, name_field):
    columns: dict[int, tuple[int, str]] = {}
    sums: dict[str, dict[int, int]] = {}
    for item in items:
        columns[item["resource"]] = (item["resource__order"], item["resource__name"])
        sums.setdefault(item[name_field], {})[item["resource"]] = item["total"]
    ordered = sorted(columns, key=lambda pk: columns[pk])
    rows = [(name, [values.get(pk, 0) for pk in ordered], sum(values.values())) for name, values in sums.items()]
    rows.sort(key=lambda row: (-row[2], row[0].lower()))
    return [columns[pk][1] for pk in ordered], rows

@economy_required
def transfer_list(request):
    period = request.GET.get("period", "30")
    if period not in dict(TRANSFER_PERIODS):
        period = "30"
    transfers = Transfer.objects.all()
    items = TransferItem.objects.filter(delivered__gt=0)
    if period != "all":
        since = timezone.now() - timedelta(days=int(period))
        transfers = transfers.filter(sent_at__gte=since)
        items = items.filter(transfer__sent_at__gte=since)

    def grouped(field):
        return _pivot(
            items.values(field, "resource", "resource__order", "resource__name")
            .annotate(total=Sum("delivered"))
            .order_by(),
            field,
        )

    sender_columns, senders = grouped("transfer__sender_name")
    receiver_columns, receivers = grouped("transfer__receiver_name")
    recent = transfers.prefetch_related(
        Prefetch("items", queryset=TransferItem.objects.select_related("resource")),
        Prefetch("deliveries", queryset=Delivery.objects.select_related("line")),
    )[:100]
    context = {
        "periods": TRANSFER_PERIODS,
        "period": period,
        "sender_columns": sender_columns,
        "senders": senders,
        "receiver_columns": receiver_columns,
        "receivers": receivers,
        "recent": recent,
    }
    return render(request, "logistics/transfer_list.html", context)

def _load_resource_weights() -> dict[str, float]:
    weights = dict(DEFAULT_WEIGHTS)
    event = AuditEvent.objects.filter(action="ranking.weights_data").order_by("-pk").first()
    if event:
        raw_text = getattr(event, "message", "") or getattr(event, "detail", "") or getattr(event, "summary", "")
        if raw_text:
            try:
                saved = json.loads(raw_text)
                for k, v in saved.items():
                    if k in weights:
                        weights[k] = float(v)
            except Exception:
                pass
    return weights

def _save_resource_weights(request, weights: dict[str, float]) -> None:
    AuditEvent.log(request, "ranking.weights_data", json.dumps(weights))

def transfer_ranking(request):
    resources = list(Resource.objects.filter(key__in=RANKING_RESOURCES).order_by("order", "name"))
    weights = _load_resource_weights()

    if request.method == "POST" and request.user.is_alliance_admin:
        new_weights = dict(weights)
        for res in resources:
            raw = (request.POST.get(f"weight_{res.key}") or "").strip().replace(",", ".")
            try:
                val = float(Decimal(raw))
                if val >= 0:
                    new_weights[res.key] = val
            except (InvalidOperation, ValueError):
                pass
        _save_resource_weights(request, new_weights)
        weights = new_weights
        messages.success(request, "Wertigkeiten gespeichert.")
        return redirect(request.get_full_path())

    direction = request.GET.get("dir") if request.GET.get("dir") in {"sent", "received", "total"} else "sent"
    selected_res = request.GET.get("res") or "all"
    period = request.GET.get("period") or "all"

    items = TransferItem.objects.select_related("transfer", "transfer__sender", "transfer__receiver", "resource").filter(
        delivered__gt=0,
        resource__key__in=RANKING_RESOURCES,
    )
    if period in {"7", "30", "90"}:
        items = items.filter(transfer__sent_at__gte=timezone.now() - timedelta(days=int(period)))

    if selected_res != "all":
        items = items.filter(resource__key=selected_res)

    totals: dict[str, dict] = defaultdict(lambda: {"name": "", "score": 0.0, "amount": 0, "count": 0})
    seen_transfers: dict[str, set] = defaultdict(set)

    def _add_entry(player_name: str | None, transfer_pk: int, amount_delta: int, score_delta: float) -> None:
        if not player_name:
            return
        key = player_name.lower()
        totals[key]["name"] = player_name
        totals[key]["amount"] += amount_delta
        totals[key]["score"] += score_delta
        if transfer_pk not in seen_transfers[key]:
            seen_transfers[key].add(transfer_pk)
            totals[key]["count"] += 1

    for item in items:
        t = item.transfer
        w = weights.get(item.resource.key, 1.0)
        weighted_score = item.delivered * w
        sender_name = t.sender.username if t.sender else t.sender_name
        receiver_name = t.receiver.username if t.receiver else t.receiver_name

        if direction == "sent":
            _add_entry(sender_name, t.pk, item.delivered, weighted_score)
        elif direction == "received":
            _add_entry(receiver_name, t.pk, item.delivered, weighted_score)
        else:
            _add_entry(sender_name, t.pk, item.delivered, weighted_score)
            _add_entry(receiver_name, t.pk, -item.delivered, -weighted_score)

    sort_key = (
        (lambda row: (-row["score"], -row["amount"], row["name"].lower()))
        if selected_res == "all"
        else (lambda row: (-row["amount"], row["name"].lower()))
    )
    ranking_rows = sorted(totals.values(), key=sort_key)

    weight_rows = [{"resource": res, "weight": weights.get(res.key, 1.0)} for res in resources]
    active_resource = next((r for r in resources if r.key == selected_res), None)

    context = {
        "direction": direction,
        "selected_res": selected_res,
        "active_resource": active_resource,
        "period": period,
        "periods": TRANSFER_PERIODS,
        "resources": resources,
        "ranking_rows": ranking_rows,
        "weight_rows": weight_rows,
    }
    return render(request, "logistics/ranking.html", context)

def _offer_lines_prefetch():
    return Prefetch("lines", queryset=OfferLine.objects.with_claimed().select_related("resource", "ship"))

def _offer_claims_prefetch():
    return Prefetch(
        "lines__claims",
        queryset=OfferClaim.objects.select_related("claimer", "line__resource", "line__ship"),
    )

@offers_required
def offer_list(request):
    form = OrderFilterForm(request.GET or None)
    status, mine = "open", False
    if form.is_valid():
        status = form.cleaned_data["status"] or "open"
        mine = form.cleaned_data["mine"]
    offers = Offer.objects.select_related("provider").prefetch_related(_offer_lines_prefetch(), _offer_claims_prefetch())
    if status != "all":
        offers = offers.filter(status=status)
    if mine:
        offers = offers.filter(provider=request.user)
    page = Paginator(offers, 50).get_page(request.GET.get("page"))
    return render(request, "logistics/offer_list.html", {"form": form, "page": page, "status": status, "mine": mine})

@offers_required
def offer_create(request):
    limit = SiteSettings.load().max_offers_per_user
    open_count = Offer.objects.filter(provider=request.user, status=Offer.Status.OPEN).count()
    if open_count >= limit:
        messages.error(request, f"Du hast bereits die maximale Anzahl von {limit} offenen Angeboten erreicht.")
        return redirect("offer_list")

    initial = {}
    home = parse_coords(request.user.home_planet)
    if home:
        initial["origin"] = "{}:{}:{}".format(*home)
    form = OfferForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            offer = Offer.objects.create(
                provider=request.user,
                origin=form.cleaned_data["origin"],
                note=form.cleaned_data["note"],
            )
            OfferLine.objects.bulk_create(
                OfferLine(offer=offer, resource=resource, ship=ship, quantity=quantity)
                for resource, ship, quantity in form.items()
            )
        AuditEvent.log(request, "offer.created", f"Angebot #{offer.pk} von {request.user}")
        messages.success(request, f"Angebot #{offer.pk} eingestellt.")
        return redirect(offer)
    return render(request, "logistics/offer_form.html", {"form": form})

@offers_required
def offer_edit(request, pk):
    offer = get_object_or_404(Offer.objects.select_related("provider"), pk=pk)
    if not offer.can_close(request.user):
        messages.error(request, "Nur das eigene Angebot oder als Admin.")
        return redirect(offer)
    if not offer.is_open:
        messages.error(request, "Nur offene Angebote lassen sich bearbeiten. Öffne es vorher wieder.")
        return redirect(offer)
    lines = list(OfferLine.objects.with_claimed().filter(offer=offer))
    initial = {
        "origin": offer.origin,
        "note": offer.note,
    }
    form = OfferForm(request.POST or None, initial=initial, lines=lines)
    if request.method == "POST" and form.is_valid():
        offer.origin = form.cleaned_data["origin"]
        offer.note = form.cleaned_data["note"]
        wanted = {(r.pk if r else None, s.pk if s else None): (r, s, q) for r, s, q in form.items()}
        with transaction.atomic():
            offer.save(update_fields=["origin", "note"])
            for line in lines:
                key = (line.resource_id, line.ship_id)
                if key not in wanted:
                    line.delete()
                    continue
                quantity = wanted.pop(key)[2]
                if line.quantity != quantity:
                    line.quantity = quantity
                    line.save(update_fields=["quantity"])
            OfferLine.objects.bulk_create(
                OfferLine(offer=offer, resource=resource, ship=ship, quantity=quantity)
                for resource, ship, quantity in wanted.values()
            )
            offer.refresh_status()
        AuditEvent.log(request, "offer.edited", f"Angebot #{offer.pk} von {offer.provider} bearbeitet")
        messages.success(request, f"Angebot #{offer.pk} gespeichert.")
        if offer.status == Offer.Status.DONE:
            messages.success(request, f"Angebot #{offer.pk} ist damit vollständig vergeben.")
        return redirect(offer)
    return render(request, "logistics/offer_form.html", {"form": form, "offer": offer})

@offers_required
def offer_detail(request, pk):
    offer = get_object_or_404(Offer.objects.select_related("provider").prefetch_related(_offer_lines_prefetch()), pk=pk)
    lines = list(offer.lines.all())
    claims = OfferClaim.objects.filter(line__offer=offer).select_related("claimer", "line__resource", "line__ship")
    initial = {"recipient_name": request.user.username}
    home = parse_coords(request.user.home_planet)
    if home:
        initial["target"] = "{}:{}:{}".format(*home)
    claim_form = OfferClaimForm(lines=lines, initial=initial) if offer.is_open and request.user.can_see_offers else None
    context = {
        "offer": offer,
        "lines": lines,
        "claims": claims,
        "claim_form": claim_form,
        "can_close": order.can_close(request.user),
    }
    return render(request, "logistics/offer_detail.html", context)

@require_POST
@offers_required
def offer_claim_create(request, pk):
    with transaction.atomic():
        offer = get_object_or_404(Offer.objects.select_for_update(), pk=pk)
        if not offer.is_open:
            messages.error(request, "Das Angebot ist nicht mehr offen.")
            return redirect(offer)
        lines = list(OfferLine.objects.with_claimed().filter(offer=offer).select_related("resource", "ship"))
        form = OfferClaimForm(request.POST, lines=lines)
        if not form.is_valid():
            for error in form.non_field_errors():
                messages.error(request, error)
            for name, errors in form.errors.items():
                if name != "__all__":
                    messages.error(request, f"{form.fields[name].label}: {' '.join(errors)}")
            return redirect(offer)
        recipient_name = form.cleaned_data["recipient_name"].strip()
        target = form.cleaned_data["target"]
        items = form.items()
        OfferClaim.objects.bulk_create(
            OfferClaim(line=line, claimer=request.user, recipient_name=recipient_name, target=target, quantity=qty)
            for line, qty in items
        )
        offer.refresh_status()
    summary = ", ".join(f"{qty} {line.item}" for line, qty in items)
    AuditEvent.log(request, "offer.claimed", f"Angebot #{offer.pk}: {summary} für {recipient_name} ({target})")
    messages.success(request, f"Angebot angenommen: {summary} für {recipient_name} ({target}).")
    return redirect(offer)

@require_POST
@offers_required
def offer_claim_delete(request, pk):
    claim = get_object_or_404(OfferClaim.objects.select_related("line__offer", "line__resource", "line__ship"), pk=pk)
    offer = claim.line.offer
    if not claim.can_delete(request.user):
        messages.error(request, "Keine Berechtigung zum Entfernen dieser Annahme.")
        return redirect(offer)
    with transaction.atomic():
        claim.delete()
        offer.refresh_status()
    messages.success(request, "Annahme entfernt.")
    return redirect(offer)

def _offer_set_status(request, pk, status, verb):
    offer = get_object_or_404(Offer.objects.select_related("provider"), pk=pk)
    if not offer.can_close(request.user):
        messages.error(request, "Nur das eigene Angebot oder als Admin.")
    else:
        if status == Offer.Status.OPEN and not offer.is_open:
            limit = SiteSettings.load().max_offers_per_user
            open_count = Offer.objects.filter(provider=offer.provider, status=Offer.Status.OPEN).count()
            if open_count >= limit:
                messages.error(request, f"Maximale Anzahl von {limit} offenen Angeboten erreicht.")
                return redirect(offer)
        offer.status = status
        offer.closed_at = timezone.now() if status != Offer.Status.OPEN else None
        offer.save(update_fields=["status", "closed_at"])
        if status == Offer.Status.OPEN:
            offer.refresh_status()
        messages.success(request, f"Angebot #{offer.pk} {verb}.")
    return redirect(offer)

@require_POST
@offers_required
def offer_close(request, pk):
    return _offer_set_status(request, pk, Offer.Status.DONE, "abgeschlossen")

@require_POST
@offers_required
def offer_cancel(request, pk):
    return _offer_set_status(request, pk, Offer.Status.CANCELLED, "storniert")

@require_POST
@offers_required
def offer_reopen(request, pk):
    return _offer_set_status(request, pk, Offer.Status.OPEN, "wieder geöffnet")

{% extends "core/base.html" %}{% load iudb %}
{% block title %}Transfer-Ranking · {% endblock %}
{% block content %}
<div class="page-head">
  <h2>Transfer-Ranking</h2>
  <nav class="subnav">
    <a href="?dir=sent&amp;res={{ selected_res }}&amp;period={{ period }}" {% if direction == "sent" %}aria-current="page"{% endif %}>Meiste gesendet</a>
    <a href="?dir=received&amp;res={{ selected_res }}&amp;period={{ period }}" {% if direction == "received" %}aria-current="page"{% endif %}>Meiste bekommen</a>
    <a href="?dir=total&amp;res={{ selected_res }}&amp;period={{ period }}" {% if direction == "total" %}aria-current="page"{% endif %}>Gesamt Ranking</a>
  </nav>
</div>

<form method="get" class="filters" style="margin-bottom: 1rem;">
  <input type="hidden" name="dir" value="{{ direction }}">
  <label>
    Ressource
    <select name="res" onchange="this.form.submit()">
      <option value="all" {% if selected_res == "all" %}selected{% endif %}>Gesamtwertung (alle Ressourcen)</option>
      {% for res in resources %}
        <option value="{{ res.key }}" {% if selected_res == res.key %}selected{% endif %}>{{ res.name }}</option>
      {% endfor %}
    </select>
  </label>
  <label>
    Zeitraum
    <select name="period" onchange="this.form.submit()">
      {% for key, label in periods %}
        <option value="{{ key }}" {% if period == key %}selected{% endif %}>{{ label }}</option>
      {% endfor %}
    </select>
  </label>
</form>

{% if selected_res == "all" %}
<p class="muted" style="margin-bottom: 1rem;">
  <small><strong>Aktuelle Wertigkeit:</strong>
    {% for entry in weight_rows %}{{ entry.resource.name }}: {{ entry.weight|floatformat:"-2" }}{% if not forloop.last %} · {% endif %}{% endfor %}
  </small>
</p>
{% endif %}

{% if user.is_alliance_admin %}
<details style="margin-bottom: 1.25rem;">
  <summary><strong>Admin: Wertigkeit der Ressourcen festlegen</strong></summary>
  <form method="post" style="margin-top: .75rem;">{% csrf_token %}
    <p class="muted"><small>Faktor pro Einheit für die Gesamtwertung (z. B. Eisen = 1, Stahl = 2, VV4A = 5).</small></p>
    <div class="qty-grid">
      {% for entry in weight_rows %}
      <div>
        <label for="weight_{{ entry.resource.key }}">{{ entry.resource.name }}</label>
        <input type="number" step="0.01" min="0" id="weight_{{ entry.resource.key }}" name="weight_{{ entry.resource.key }}" value="{{ entry.weight }}">
      </div>
      {% endfor %}
    </div>
    <button type="submit" style="margin-top: .75rem;">Wertigkeiten speichern</button>
  </form>
</details>
{% endif %}

<div class="overflow-auto">
<table class="striped">
  <thead>
    <tr>
      <th style="width: 4rem;">Platz</th>
      <th>Spieler</th>
      <th class="num">Transfers</th>
      {% if selected_res == "all" %}
        <th class="num">Gesamtpunkte</th>
        <th class="num">Gesamtmenge</th>
      {% else %}
        <th class="num">Menge ({{ active_resource.name }})</th>
      {% endif %}
    </tr>
  </thead>
  <tbody>
  {% for row in ranking_rows %}
    <tr>
      <td><strong>#{{ forloop.counter }}</strong></td>
      <td>{{ row.name }}</td>
      <td class="num">{{ row.count|de_number }}</td>
      {% if selected_res == "all" %}
        <td class="num"><strong>{{ row.score|floatformat:0|de_number }}</strong></td>
        <td class="num muted">{{ row.amount|de_number }}</td>
      {% else %}
        <td class="num"><strong>{{ row.amount|de_number }}</strong></td>
      {% endif %}
    </tr>
  {% empty %}
    <tr><td colspan="5" class="muted">Noch keine Transfers im gewählten Zeitraum vorhanden.</td></tr>
  {% endfor %}
  </tbody>
</table>
</div>
{% endblock %}
