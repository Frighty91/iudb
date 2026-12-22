from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model

from ingest.handlers import Outcome, handles
from techtree.models import Resource
from techtree.ships import ship_for_name

from .models import Transfer, TransferItem, TransferShip, TreasuryEntry


def _user(name: str):
    return get_user_model().objects.filter(username__iexact=name.strip(), is_active=True).first()


def _coords(value) -> str:
    return "{}:{}:{}".format(*value)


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

    changed = created
    if data.get("is_ship_transfer"):
        counts: dict[str, int] = {}
        for entry in data["ships"]:
            name = entry["ship"][:150]
            counts[name] = counts.get(name, 0) + entry["count"]
        for name, count in counts.items():
            ship = ship_for_name(name)
            _, ship_created = TransferShip.objects.update_or_create(
                transfer=transfer, ship_name=name, defaults={"count": count, "ship": ship}
            )
            changed = changed or ship_created
        if counts:
            TransferShip.objects.filter(transfer=transfer).exclude(ship_name__in=counts).delete()
    else:
        amounts: dict[int, dict] = {}
        for cargo in data["cargo"]:
            resource = Resource.for_name(cargo["resource"])
            entry = amounts.setdefault(resource.pk, {"delivered": 0, "expired": 0, "returned": 0})
            for field in entry:
                entry[field] += cargo[field]
        for resource_id, values in amounts.items():
            _, item_created = TransferItem.objects.update_or_create(
                transfer=transfer, resource_id=resource_id, defaults=values
            )
            changed = changed or item_created
        TransferItem.objects.filter(transfer=transfer).exclude(resource_id__in=amounts).delete()

    prefix = "Schiffsübergabe" if data.get("is_ship_transfer") else "Transport"
    message = f"{prefix} {transfer}"
    if created:
        return Outcome("created", message)
    return Outcome("duplicate" if not changed else "updated", message)


# A tax payment shows up in "Meine Steuerhistorie" and the transaction history with
# times up to a minute apart; within this window and with the same amount it is one payment.
TAX_MATCH_WINDOW = timedelta(minutes=10)


def _same_tax(name: str, amount: Decimal, booked_at):
    return TreasuryEntry.objects.filter(
        kind=TreasuryEntry.Kind.TAX,
        actor_name__iexact=name,
        amount=amount,
        booked_at__range=(booked_at - TAX_MATCH_WINDOW, booked_at + TAX_MATCH_WINDOW),
    )


@handles("alliance_treasury")
def save_treasury(record, paste):
    """Store each booking once; pasting the page again only adds new bookings.

    The own tax history counts for the page owner. A tax payment already known from the
    other list is not stored again; one known only from the own history gets the time and
    balance of the transaction history once that list shows it.
    """
    users: dict[str, object] = {}

    def user(name: str):
        if name and name.lower() not in users:
            users[name.lower()] = _user(name)
        return users.get(name.lower()) if name else None

    data = record.data
    created = 0
    for entry in data["entries"]:
        balance = None if entry.get("balance") is None else Decimal(entry["balance"])
        key = {
            "kind": entry["kind"],
            "booked_at": entry["booked_at"],
            "actor_name": entry["actor"][:100],
            "recipient_name": entry.get("recipient", "")[:100],
            "amount": Decimal(entry["amount"]),
        }
        existing = TreasuryEntry.objects.filter(**key)
        existing = existing.filter(balance__isnull=True) if balance is None else existing.filter(balance=balance)
        if existing.exists():
            continue
        if key["kind"] == TreasuryEntry.Kind.TAX and balance is not None:
            own = _same_tax(key["actor_name"], key["amount"], key["booked_at"]).filter(balance__isnull=True).first()
            if own:
                own.booked_at, own.balance = key["booked_at"], balance
                own.save(update_fields=["booked_at", "balance"])
                continue
        TreasuryEntry.objects.create(
            **key,
            balance=balance,
            actor=user(key["actor_name"]),
            recipient=user(key["recipient_name"]),
            paste=paste,
        )
        created += 1

    own_tax = data.get("own_tax") or []
    owner = data.get("owner") or (paste.submitted_by.username if paste and paste.submitted_by else "")
    own_created = 0
    if owner:
        for payment in own_tax:
            amount = Decimal(payment["amount"])
            if _same_tax(owner, amount, payment["booked_at"]).exists():
                continue
            TreasuryEntry.objects.create(
                kind=TreasuryEntry.Kind.TAX,
                booked_at=payment["booked_at"],
                actor_name=owner[:100],
                amount=amount,
                actor=user(owner),
                paste=paste,
            )
            own_created += 1

    parts = [f"{created} neue von {len(data['entries'])} Buchungen"]
    if own_tax:
        parts.append(f"{own_created} neue von {len(own_tax)} eigenen Steuerzahlungen ({owner})")
    if created or own_created:
        return Outcome("created", "Allianzkasse: " + ", ".join(parts))
    return Outcome("duplicate", "Allianzkasse: alles schon vorhanden")
