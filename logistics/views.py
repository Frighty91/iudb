import json
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Prefetch, Q, Sum
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import economy_required, permission_flag_required
from core.models import SiteSettings
from techtree.models import Resource

from .fleet import bookmarklet_href, fleet_order, in_visibility
from .forms import DeliveryForm, OfferClaimForm, OfferForm, OrderFilterForm, OrderForm
from .models import (
    Delivery,
    Offer,
    OfferClaim,
    OfferLine,
    Order,
    OrderLine,
    RankingShip,
    Transfer,
    TransferItem,
    TreasuryEntry,
)
from .planets import own_planets
from .ranking_ships import RANKING_RESOURCES, resource_columns, settings_groups, ship_rows, unknown_ship_names

orders_required = permission_flag_required("can_orders", "Du hast keine Berechtigung für Bestellungen.")
offers_required = permission_flag_required("can_offers", "Du hast keine Berechtigung für Angebote.")

TRANSFER_PERIODS = [("7", "7 Tage"), ("30", "30 Tage"), ("90", "90 Tage"), ("all", "alle")]

# Weight key for credits paid into or out of the alliance treasury; it is not a Resource.
TREASURY_WEIGHT_KEY = "allianzkasse"
TREASURY_WEIGHT_LABEL = "Allianzkasse (Credits)"
DEFAULT_WEIGHTS = {
    "eisen": 1.0,
    "stahl": 2.0,
    "vv4a": 5.0,
    "chemie": 3.0,
    "eis": 2.0,
    "wasser": 2.0,
    "energie": 0.5,
    "credits": 1.0,
    TREASURY_WEIGHT_KEY: 1.0,
}


def _lines_prefetch():
    return Prefetch("lines", queryset=OrderLine.objects.with_delivered().select_related("resource", "ship"))


def _flash_form_errors(request, form):
    for error in form.non_field_errors():
        messages.error(request, error)
    for name, errors in form.errors.items():
        if name != "__all__":
            messages.error(request, f"{form.fields[name].label}: {' '.join(errors)}")


def _create_lines(model, items, **parent):
    model.objects.bulk_create(model(resource=r, ship=s, quantity=q, **parent) for r, s, q in items)


def _sync_lines(lines, items, model, **parent):
    """Update quantities of existing lines, delete dropped ones and create new ones from ``form.items()``."""
    wanted = {(r.pk if r else None, s.pk if s else None): (r, s, q) for r, s, q in items}
    for line in lines:
        key = (line.resource_id, line.ship_id)
        if key not in wanted:
            line.delete()
            continue
        quantity = wanted.pop(key)[2]
        if line.quantity != quantity:
            line.quantity = quantity
            line.save(update_fields=["quantity"])
    _create_lines(model, wanted.values(), **parent)


def _list_filter(request):
    form = OrderFilterForm(request.GET or None)
    if form.is_valid():
        return form, form.cleaned_data["status"] or "open", form.cleaned_data["mine"]
    return form, "open", False


@orders_required
def order_list(request):
    Order.spawn_due_recurring()
    form, status, mine = _list_filter(request)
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

    planets = own_planets(request.user)
    form = OrderForm(request.POST or None, initial={"planet": planets[0][0] if planets else ""}, planets=planets)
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
            _create_lines(OrderLine, form.items(), order=order)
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
    planets = own_planets(order.requester)
    known = order.coords in {coords for coords, _ in planets}
    initial = {
        "planet": order.coords if known else "",
        "target": "" if known else order.coords,
        "priority": order.priority,
        "purpose": order.purpose,
        "note": order.note,
        "is_recurring": order.is_recurring,
        "interval_days": order.interval_days or 7,
    }
    form = OrderForm(request.POST or None, initial=initial, lines=lines, planets=planets)
    if request.method == "POST" and form.is_valid():
        order.galaxy, order.system, order.position = form.cleaned_data["target"]
        for field in ("priority", "purpose", "note"):
            setattr(order, field, form.cleaned_data[field])
        is_recurring = bool(form.cleaned_data.get("is_recurring"))
        interval_days = form.cleaned_data.get("interval_days") if is_recurring else None
        order.is_recurring = is_recurring
        order.interval_days = interval_days
        if is_recurring and interval_days:
            if not order.next_run_at:
                order.next_run_at = timezone.now() + timedelta(days=interval_days)
        else:
            order.next_run_at = None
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
            _sync_lines(lines, form.items(), OrderLine, order=order)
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
    series = _find_active_series(order)
    context = {
        "order": order,
        "series": series,
        "has_series": series is not None,
        "lines": lines,
        "deliveries": deliveries,
        "delivery_form": DeliveryForm(lines=lines) if order.is_open and request.user.can_see_orders else None,
        "can_close": order.can_close(request.user),
        "fleet_order": fleet_order(order) if order.is_open and request.user.can_submit else "",
        "out_of_range": order.is_open
        and in_visibility(request.user.effective_visibility_range, order.galaxy, order.system) is False,
    }
    return render(request, "logistics/order_detail.html", context)


@orders_required
def fleet_bookmarklet(request):
    """Set-up page for the bookmarklet "aktuelle Bestellung ausfüllen"."""
    return render(request, "logistics/fleet_bookmarklet.html", {"bookmarklet_href": bookmarklet_href()})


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
            _flash_form_errors(request, form)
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


def _find_active_series(order):
    if order.is_recurring:
        return order
    return (
        Order.objects.filter(
            requester=order.requester,
            galaxy=order.galaxy,
            system=order.system,
            position=order.position,
            purpose=order.purpose,
            is_recurring=True,
        )
        .order_by("-pk")
        .first()
    )


def _stop_series_record(series) -> bool:
    if series is None or not series.is_recurring:
        return False
    series.is_recurring = False
    series.interval_days = None
    series.next_run_at = None
    series.save(update_fields=["is_recurring", "interval_days", "next_run_at"])
    return True


def _close(request, pk, status, verb, stop_series=False):
    order = get_object_or_404(Order.objects.select_related("requester"), pk=pk)
    if not order.can_close(request.user):
        messages.error(request, "Nur die eigene Bestellung oder als Admin.")
    elif not order.is_open:
        messages.error(request, "Die Bestellung ist nicht mehr offen.")
    else:
        order.status, order.closed_at, order.closed_by = status, timezone.now(), request.user
        order.save(update_fields=["status", "closed_at", "closed_by"])
        if stop_series:
            _stop_series_record(_find_active_series(order))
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
def order_stop_series(request, pk):
    order = get_object_or_404(Order.objects.select_related("requester"), pk=pk)
    if not order.can_close(request.user):
        messages.error(request, "Nur die eigene Bestellung oder als Admin.")
    elif not _stop_series_record(_find_active_series(order)):
        messages.info(request, "Diese Bestellung hat keine aktive Serie.")
    else:
        AuditEvent.log(request, "order.series_stopped", f"Nachfolgende Serie von Bestellung #{order.pk} gelöscht")
        messages.success(request, f"Nachfolgende Serie von Bestellung #{order.pk} gelöscht.")
    return redirect(order)


@require_POST
@orders_required
def order_cancel_series(request, pk):
    return _close(request, pk, Order.Status.CANCELLED, "storniert und Serie sofort beendet", stop_series=True)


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


def _signed(count: int, direction: str) -> str:
    """Ship count for the tooltip; the total ranking marks received ships with a minus sign."""
    text = f"{abs(count):,}".replace(",", ".")
    if direction != "total":
        return text
    return f"+{text}" if count > 0 else f"−{text}"


def _without_self_transfers(qs, prefix=""):
    """Leave out transports a player sends to themselves (from one own planet to another).

    ``prefix`` is the path to the transfer, e.g. ``"transfer__"`` for transfer items."""
    return (
        qs.annotate(_from_name=Lower(f"{prefix}sender_name"), _to_name=Lower(f"{prefix}receiver_name"))
        .exclude(_from_name=F("_to_name"))
        .exclude(Q(**{f"{prefix}sender__isnull": False}) & Q(**{f"{prefix}sender": F(f"{prefix}receiver")}))
    )


def transfer_ranking(request):
    resources = list(Resource.objects.filter(key__in=RANKING_RESOURCES).order_by("order", "name"))
    weights = _load_resource_weights()

    if request.method == "POST" and request.user.is_alliance_admin:
        new_weights = dict(weights)
        for key in [res.key for res in resources] + [TREASURY_WEIGHT_KEY]:
            raw = (request.POST.get(f"weight_{key}") or "").strip().replace(",", ".")
            try:
                val = float(Decimal(raw))
                if val >= 0:
                    new_weights[key] = val
            except (InvalidOperation, ValueError):
                pass
        _save_resource_weights(request, new_weights)
        weights = new_weights
        messages.success(request, "Wertigkeiten gespeichert.")
        return redirect(request.get_full_path())

    direction = request.GET.get("dir") if request.GET.get("dir") in {"sent", "received", "total"} else "total"
    selected_res = request.GET.get("res") or "all"
    period = request.GET.get("period") or "all"
    with_ships = request.GET.get("ships") == "1"

    items = TransferItem.objects.select_related(
        "transfer", "transfer__sender", "transfer__receiver", "resource"
    ).filter(
        delivered__gt=0,
        resource__key__in=RANKING_RESOURCES,
    )
    # transports to oneself (one own planet to another) are no transfer between members (user, 2026-12-29)
    items = _without_self_transfers(items, "transfer__")
    if period in {"7", "30", "90"}:
        items = items.filter(transfer__sent_at__gte=timezone.now() - timedelta(days=int(period)))

    if selected_res != "all":
        items = items.filter(resource__key=selected_res)

    totals: dict[str, dict] = defaultdict(
        lambda: {"name": "", "score": 0.0, "amount": 0, "count": 0, "treasury": 0.0, "ships": 0.0}
    )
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

    # Alliance treasury: deposits and tax are credits sent by the payer, payouts credits
    # received by the recipient. Bookings are not counted as transfers.
    include_treasury = selected_res in {"all", "credits"}
    if include_treasury:
        treasury_weight = weights.get(TREASURY_WEIGHT_KEY, 1.0)
        bookings = TreasuryEntry.objects.select_related("actor", "recipient")
        if period in {"7", "30", "90"}:
            bookings = bookings.filter(booked_at__gte=timezone.now() - timedelta(days=int(period)))

        def _add_treasury(player_name: str, amount: float) -> None:
            if not player_name:
                return
            row = totals[player_name.lower()]
            row["name"] = row["name"] or player_name
            row["amount"] += amount
            row["score"] += amount * treasury_weight
            row["treasury"] += amount

        for booking in bookings:
            amount = float(booking.amount)
            if booking.kind == TreasuryEntry.Kind.PAYOUT:
                if direction in {"received", "total"}:
                    name = booking.recipient.username if booking.recipient else booking.recipient_name
                    _add_treasury(name, amount if direction == "received" else -amount)
            elif direction in {"sent", "total"}:
                _add_treasury(booking.actor.username if booking.actor else booking.actor_name, amount)

    # Ship transfers ("Schiffsübergabe berücksichtigen"): the building costs of the ticked ships
    # count per resource, as sent by the fleeter and received by the receiver.
    def _add_ships(player_name: str, amount: int, ship_name: str, count: int) -> None:
        row = totals[player_name.lower()]
        row["ships"] += amount
        row.setdefault("ship_counts", {})
        row["ship_counts"][ship_name] = row["ship_counts"].get(ship_name, 0) + count

    if with_ships:
        transfers = _without_self_transfers(Transfer.objects.all())
        if period in {"7", "30", "90"}:
            transfers = transfers.filter(sent_at__gte=timezone.now() - timedelta(days=int(period)))
        for t, ship_name, count, costs in ship_rows(transfers):
            if selected_res == "all":
                amount = sum(costs.values())
                score = sum(value * weights.get(key, 1.0) for key, value in costs.items())
            else:
                amount = costs.get(selected_res, 0)
                score = amount * weights.get(selected_res, 1.0)
            if not amount:
                continue
            sender_name = t.sender.username if t.sender else t.sender_name
            receiver_name = t.receiver.username if t.receiver else t.receiver_name
            if direction in {"sent", "total"} and sender_name:
                _add_entry(sender_name, t.pk, amount, score)
                _add_ships(sender_name, amount, ship_name, count)
            if direction in {"received", "total"} and receiver_name:
                sign = 1 if direction == "received" else -1
                _add_entry(receiver_name, t.pk, sign * amount, sign * score)
                _add_ships(receiver_name, sign * amount, ship_name, sign * count)

    sort_key = (
        (lambda row: (-row["score"], -row["amount"], row["name"].lower()))
        if selected_res == "all"
        else (lambda row: (-row["amount"], row["name"].lower()))
    )
    ranking_rows = sorted(totals.values(), key=sort_key)
    for row in ranking_rows:
        # tooltip of "davon Schiffe": one line per ship type, most first ("+" sent, "−" received in the total)
        counts = sorted((row.get("ship_counts") or {}).items(), key=lambda item: (-abs(item[1]), item[0].lower()))
        row["ship_tip"] = "\n".join(f"{name}: {_signed(count, direction)}" for name, count in counts if count)

    weight_rows = [{"resource": res, "weight": weights.get(res.key, 1.0)} for res in resources]
    weight_rows.append(
        {
            "resource": {"key": TREASURY_WEIGHT_KEY, "name": TREASURY_WEIGHT_LABEL},
            "weight": weights.get(TREASURY_WEIGHT_KEY, 1.0),
        }
    )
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
        "include_treasury": include_treasury,
        "with_ships": with_ships,
        "show_ships": with_ships,
    }
    return render(request, "logistics/ranking.html", context)


@permission_flag_required("can_view_admin_placeholder2", "Kein Zugriff auf die Rankingauswertung.")
def ranking_settings(request):
    """Administration → Rankingauswertung: ships that count with "Schiffsübergabe berücksichtigen"
    and their costs per resource. "Standard" or an empty field: tech-tree costs."""
    resources = resource_columns()
    groups = settings_groups(resources)
    if request.method == "POST":
        settings = {setting.ship_id: setting for setting in RankingShip.objects.all()}
        changed = []
        for _, entries in groups:
            for entry in entries:
                ship = entry["ship"]
                included = request.POST.get(f"include_{ship.pk}") == "1"
                standard = request.POST.get(f"standard_{ship.pk}") == "1"
                costs = {}
                for res in [] if standard else resources:
                    raw = (request.POST.get(f"cost_{ship.pk}_{res.key}") or "").strip()
                    raw = raw.replace(".", "").replace(" ", "")
                    if raw.isdigit():
                        costs[res.key] = int(raw)
                setting = settings.get(ship.pk)
                if setting is None and not included and not costs:
                    continue
                if setting is None or (setting.included, setting.costs or {}) != (included, costs):
                    RankingShip.objects.update_or_create(ship=ship, defaults={"included": included, "costs": costs})
                    own = ", ".join(f"{key} {value}" for key, value in costs.items()) or "Techtree"
                    changed.append(f"{ship.name}: {'ja' if included else 'nein'} ({own})")
        if changed:
            AuditEvent.log(request, "ranking.ships", "; ".join(changed))
        messages.success(request, "Rankingauswertung gespeichert.")
        return redirect("ranking_settings")
    return render(
        request,
        "logistics/ranking_settings.html",
        {"groups": groups, "resources": resources, "unknown_names": unknown_ship_names()},
    )


def _offer_lines_prefetch():
    return Prefetch("lines", queryset=OfferLine.objects.with_claimed().select_related("resource", "ship"))


def _offer_claims_prefetch():
    return Prefetch(
        "lines__claims",
        queryset=OfferClaim.objects.select_related("claimer", "line__resource", "line__ship"),
    )


@offers_required
def offer_list(request):
    form, status, mine = _list_filter(request)
    offers = Offer.objects.select_related("provider").prefetch_related(
        _offer_lines_prefetch(), _offer_claims_prefetch()
    )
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

    planets = own_planets(request.user)
    form = OfferForm(request.POST or None, initial={"origin_planet": planets[0][0] if planets else ""}, planets=planets)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            offer = Offer.objects.create(
                provider=request.user,
                origin=form.cleaned_data["origin"],
                note=form.cleaned_data["note"],
            )
            _create_lines(OfferLine, form.items(), offer=offer)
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
    planets = own_planets(offer.provider)
    known = offer.origin in {coords for coords, _ in planets}
    initial = {
        "origin_planet": offer.origin if known else "",
        "origin": "" if known else offer.origin,
        "note": offer.note,
    }
    form = OfferForm(request.POST or None, initial=initial, lines=lines, planets=planets)
    if request.method == "POST" and form.is_valid():
        offer.origin = form.cleaned_data["origin"]
        offer.note = form.cleaned_data["note"]
        with transaction.atomic():
            offer.save(update_fields=["origin", "note"])
            _sync_lines(lines, form.items(), OfferLine, offer=offer)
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
    planets = own_planets(request.user)
    initial = {"recipient_name": request.user.username, "target_planet": planets[0][0] if planets else ""}
    claim_form = (
        OfferClaimForm(lines=lines, initial=initial, planets=planets)
        if offer.is_open and request.user.can_see_offers
        else None
    )
    context = {
        "offer": offer,
        "lines": lines,
        "claims": claims,
        "claim_form": claim_form,
        "can_close": offer.can_close(request.user),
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
        form = OfferClaimForm(request.POST, lines=lines, planets=own_planets(request.user))
        if not form.is_valid():
            _flash_form_errors(request, form)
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
