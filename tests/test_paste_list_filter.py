from django.urls import reverse
from django.utils import timezone

from ingest.services import submit
from tests.helpers import fixture_text


def _ids(response):
    return [paste.pk for paste in response.context["page"]]


def test_paste_list_filters_in_the_table_head(admin_client, admin_user, make_user):
    """Filter row in the head of "Eingefügte Texte": number, date, member, parser, status (user, 2026-12-30)."""
    other = make_user("andere")
    scan = submit(fixture_text("galaxy_system_handy_2026-12-21.txt"), admin_user).paste
    junk = submit("kein Spieltext von andere", other).paste
    url = reverse("paste_list")

    page = admin_client.get(url).content.decode()
    assert 'class="filter-row"' in page and 'name="parser"' in page and 'name="von"' in page

    assert _ids(admin_client.get(url, {"nr": str(junk.pk)})) == [junk.pk]
    assert _ids(admin_client.get(url, {"von": str(other.pk)})) == [junk.pk]
    assert _ids(admin_client.get(url, {"parser": scan.parser_key})) == [scan.pk]
    assert _ids(admin_client.get(url, {"parser": "-"})) == [junk.pk]
    assert _ids(admin_client.get(url, {"status": junk.status})) == [junk.pk]
    day = timezone.localdate(scan.submitted_at).isoformat()
    assert {scan.pk, junk.pk} <= set(_ids(admin_client.get(url, {"datum": day})))
    assert _ids(admin_client.get(url, {"datum": "2000-01-01"})) == []
    assert admin_client.get(url, {"datum": "kaputt"}).status_code == 200


def test_members_see_only_their_own_texts_and_no_member_filter(member_client, member, make_user):
    other = make_user("andere")
    own = submit("kein Spieltext eins", member).paste
    submit("kein Spieltext zwei", other)
    response = member_client.get(reverse("paste_list"), {"von": str(other.pk)})
    assert _ids(response) == [own.pk]
    assert 'name="von"' not in response.content.decode()
