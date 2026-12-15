from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone

from ingest.handlers import Outcome, handles
from techtree.models import Resource, TechItem

from .models import Delivery, Order, Transfer, TransferItem

def _user(name: str):
    return get_user_model().objects.filter(username__iexact=name.strip(), is_active=True).first()

def _coords(value) -> str:
    return "{}:{}:{}".format(*value)

def _find_ship(raw_name: str):
    name = raw_name.strip()
    short = name.split("(")[0].strip()
    return (
        TechItem.objects.filter(kind=TechItem.Kind.SHIP)
        .filter(Q(name__iexact=name) | Q(name__iexact=short) | Q(name__istartswith=short))
        .order_by("pk")
        .first()
    )

def match_orders(transfer: Transfer, ships: list[dict] | None = None) -> str:
    """Book a transport or ship transfer as delivery to the receiver's open order at the target planet."""
    if transfer.matched_at is not None:
        return ""
    transfer.matched_at = timezone.now()
    transfer.save(update_fields=["matched_at"])
    if transfer.sender is None or transfer.receiver is None:
        return ""
    galaxy, system, position = (int(part) for part in transfer.target.split(":"))
    orders = list(
        Order.objects.select_for_update().filter(
            status=Order.Status.OPEN, requester=transfer.receiver, galaxy=galaxy, system=system, position=position
        )
    )
    if len(orders) != 1:
        return f" {len(orders)} offene Bestellungen passen, keine Lieferung gebucht." if orders else ""
    order = orders[0]
    res_lines = {line.resource_id: line for line in order.lines.with_delivered().filter(resource__isnull=False)}
    booked = []
    for item in transfer.items.select_related("resource"):
        line = res_lines.get(item.resource_id)
        quantity = min(item.delivered, line.remaining) if line else 0
        if quantity > 0:
            Delivery.objects.create(line=line, supplier=transfer.sender, quantity=quantity, transfer=transfer)
            booked.append(f"{quantity} {item.resource}")

    if ships:
        ship_lines = {line.ship_id: line for line in order.lines.with_delivered().filter(ship__isnull=False)}
        for entry in ships:
            ship_obj = _find_ship(entry["ship"])
            if not ship_obj:
                continue
            line = ship_lines.get(ship_obj.pk)
            quantity = min(entry["count"], line.remaining) if line else 0
            if quantity > 0:
                Delivery.objects.create(line=line, supplier=transfer.sender, quantity=quantity, transfer=transfer)
                booked.append(f"{quantity} {ship_obj.name}")

    if not booked:
        return ""
    order.refresh_status()
    return f" Als Lieferung zu Bestellung #{order.pk} gebucht: {', '.join(booked)}."

@handles("transport")
def save_transport(record, paste):
    data = record.data
    key = {
        "sent_at": data["sent_at"],
        "sender_name": data["sender"][:100],
        "receiver_name": data["receiver"][:100],
        "start": _coords(data["start"]),
        "target": _coords(data["target"]),
    }
    transfer = Transfer.objects.filter(**key).first()
    created = transfer is None
    if created:
        transfer = Transfer.objects.create(**key, paste=paste)
    transfer.sender = _user(key["sender_name"])
    transfer.receiver = _user(key["receiver_name"])
    transfer.status_text = data.get("status", "")[:100]
    transfer.save(update_fields=["sender", "receiver", "status_text"])

    amounts: dict[int, dict] = {}
    for cargo in data["cargo"]:
        resource = Resource.for_name(cargo["resource"])
        entry = amounts.setdefault(resource.pk, {"delivered": 0, "expired": 0, "returned": 0})
        for field in entry:
            entry[field] += cargo[field]
    changed = created
    for resource_id, values in amounts.items():
        _, item_created = TransferItem.objects.update_or_create(
            transfer=transfer, resource_id=resource_id, defaults=values
        )
        changed = changed or item_created
    TransferItem.objects.filter(transfer=transfer).exclude(resource_id__in=amounts).delete()

    ships = data.get("ships") or []
    prefix = "Schiffsübergabe" if data.get("is_ship_transfer") else "Transport"
    message = f"{prefix} {transfer}" + match_orders(transfer, ships=ships)
    if created:
        return Outcome("created", message)
    return Outcome("duplicate" if not changed else "updated", message)
