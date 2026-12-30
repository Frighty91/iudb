import json

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from accounts.models import AuditEvent
from techtree.models import Cost, OwnedTech, Requirement, Resource, TechItem


def _tree():
    iron = Resource.objects.create(key="eisen", name="Eisen", order=10)
    lab = TechItem.objects.create(name="Bautechnik", slug="bautechnik", kind="research", fp=250)
    mine = TechItem.objects.create(
        name="kleine Eisenmine", slug="kleine-eisenmine", kind="building", duration="3 Std.", attributes={"workers": 10}
    )
    Cost.objects.create(item=mine, resource=iron, amount=100)
    Requirement.objects.create(item=mine, requires=lab, origin=mine)
    return lab, mine


def _upload(data):
    return SimpleUploadedFile("techtree.json", json.dumps(data).encode(), content_type="application/json")


def test_export_and_import_restore_the_tree(admin_client, admin_user):
    """Export before the round ends, import again afterwards (user, 2026-12-30)."""
    lab, mine = _tree()
    OwnedTech.objects.create(user=admin_user, item=mine)
    response = admin_client.get(reverse("tech_export"))
    assert response["Content-Disposition"].startswith('attachment; filename="iudb-techtree-')
    data = json.loads(response.content)
    assert data["format"] == "iudb-techtree" and len(data["items"]) == 2
    exported = {item["slug"]: item for item in data["items"]}
    assert exported["kleine-eisenmine"]["costs"] == {"eisen": 100}
    assert exported["kleine-eisenmine"]["requires"] == [
        {"slug": "bautechnik", "min_level": None, "origin": "kleine-eisenmine"}
    ]
    assert "owned" not in json.dumps(data)

    TechItem.objects.all().delete()
    response = admin_client.post(reverse("tech_transfer"), {"datei": _upload(data)})
    assert response.context["result"] == {"created": 2, "updated": 0, "kept": 0}
    mine = TechItem.objects.get(slug="kleine-eisenmine")
    assert mine.duration == "3 Std." and mine.attributes == {"workers": 10}
    assert {c.resource.key: c.amount for c in mine.costs.all()} == {"eisen": 100}
    assert [r.requires.slug for r in mine.requirements.all()] == ["bautechnik"]
    assert AuditEvent.objects.filter(action="techtree.imported").exists()


def test_import_keeps_existing_entries_unless_overwrite(admin_client):
    lab, mine = _tree()
    data = admin_client.get(reverse("tech_export")).json()
    for item in data["items"]:
        if item["slug"] == "bautechnik":
            item["fp"] = 999
    response = admin_client.post(reverse("tech_transfer"), {"datei": _upload(data)})
    assert response.context["result"] == {"created": 0, "updated": 0, "kept": 2}
    assert TechItem.objects.get(slug="bautechnik").fp == 250
    response = admin_client.post(reverse("tech_transfer"), {"datei": _upload(data), "ueberschreiben": "1"})
    assert response.context["result"]["updated"] == 2
    assert TechItem.objects.get(slug="bautechnik").fp == 999
    assert Requirement.objects.filter(item__slug="kleine-eisenmine").count() == 1


def test_import_rejects_other_files_and_is_for_admins(admin_client, member_client):
    response = admin_client.post(reverse("tech_transfer"), {"datei": _upload({"foo": 1})})
    assert response.context["error"] == "Das ist keine Techtree-Sicherung aus iudb."
    bad = SimpleUploadedFile("x.json", b"{kaputt", content_type="application/json")
    assert admin_client.post(reverse("tech_transfer"), {"datei": bad}).context["error"].startswith("Die Datei ist kein")
    assert member_client.get(reverse("tech_transfer")).status_code == 200
    assert 'name="datei"' not in member_client.get(reverse("tech_transfer")).content.decode()
    assert member_client.post(reverse("tech_transfer"), {"datei": _upload({})}).status_code == 403
