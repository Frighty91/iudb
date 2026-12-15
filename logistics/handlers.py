from django.contrib.auth import get_user_model

from ingest.handlers import Outcome, handles
from techtree.models import Resource

from .models import Transfer, TransferItem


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
    if not data.get("is_ship_transfer"):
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
