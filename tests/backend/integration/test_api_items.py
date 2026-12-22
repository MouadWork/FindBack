"""Items, secrets, ``/me`` and ``/ready`` over HTTP on the emulator."""

import pytest
from fastapi.testclient import TestClient

from findback_backend.security.photo_tokens import issue_approval_token
from findback_contracts.enums import PhotoCheckResult
from tests.backend.integration._http import ITEM, call, code, new_key, post_item, url
from tests.backend.integration.conftest import Services
from tests.backend.unit.policies._samples import ATTACKER, CLAIMANT, FINDER
from tests.fakes.actors import CLIENT_HEADERS, auth_headers
from tests.fakes.images import encoded, photo

pytestmark = pytest.mark.integration


def test_ready_reaches_firestore(api: TestClient) -> None:
    response = api.get(url("/ready"))
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_me_returns_the_actor_without_an_email(api: TestClient) -> None:
    response = call(api, "GET", "/me", FINDER)
    assert response.json() == {"uid": FINDER.uid, "displayName": "Amine"}
    assert api.get(url("/me")).status_code == 401


def test_create_then_read_publicly_without_owner_uid(api: TestClient) -> None:
    item_id = post_item(api, FINDER)
    public = api.get(url(f"/items/{item_id}"))
    assert public.status_code == 200
    body = public.json()
    assert (body["id"], body["ownerName"], body["title"]) == (item_id, "Amine", ITEM["title"])
    assert "ownerUid" not in body
    assert "expectedDetails" not in body
    listed = api.get(url("/items")).json()["items"]
    assert [item["id"] for item in listed] == [item_id]
    assert all("ownerUid" not in item for item in listed)


def test_list_filters_are_bound_from_the_query(api: TestClient) -> None:
    found = post_item(api, FINDER)
    lost = post_item(api, CLAIMANT, type="lost", expectedDetails="")
    only_lost = api.get(url("/items"), params={"type": "lost"}).json()["items"]
    assert [item["id"] for item in only_lost] == [lost]
    by_area = api.get(url("/items"), params={"campusArea": "science", "type": "found"})
    assert [item["id"] for item in by_area.json()["items"]] == [found]
    assert api.get(url("/items"), params={"keywords": ["earbuds", "black"]}).status_code == 200


@pytest.mark.parametrize(
    "params",
    [{"bogus": "echo-marker-1"}, {"type": "echo-marker-2"}, {"status": "echo-marker-3"}],
)
def test_list_refuses_unknown_or_invalid_filters(api: TestClient, params: dict[str, str]) -> None:
    response = api.get(url("/items"), params=params)
    assert code(response) == (422, "validation_failed")
    assert "echo-marker" not in response.text
    assert "bogus" not in response.text


def test_missing_item_is_404(api: TestClient) -> None:
    assert code(api.get(url("/items/no-such-item"))) == (404, "not_found")


def test_create_needs_a_valid_idempotency_key(api: TestClient) -> None:
    for key in (None, "short"):
        response = call(api, "POST", "/items", FINDER, json=ITEM, key=key)
        assert code(response) == (400, "idempotency_key_required")
    assert api.get(url("/items")).json()["items"] == []


def test_create_replays_and_refuses_a_reused_key(api: TestClient) -> None:
    key = new_key()
    first = call(api, "POST", "/items", FINDER, json=ITEM, key=key)
    again = call(api, "POST", "/items", FINDER, json=ITEM, key=key)
    assert (first.status_code, again.status_code) == (201, 201)
    assert again.json() == first.json()
    assert "idempotent-replayed" not in first.headers
    assert again.headers["idempotent-replayed"] == "true"
    changed = call(api, "POST", "/items", FINDER, json={**ITEM, "title": "Other"}, key=key)
    assert code(changed) == (422, "idempotency_key_reused")
    assert len(api.get(url("/items")).json()["items"]) == 1


def test_create_refuses_unknown_fields_and_unapproved_thumbnails(api: TestClient) -> None:
    unknown = call(api, "POST", "/items", FINDER, json={**ITEM, "ownerUid": "x"}, key=new_key())
    assert code(unknown) == (422, "validation_failed")
    thumb = {
        **ITEM,
        "thumbnailDataUrl": "data:image/png;base64,AAAA",
        "approvalToken": "token",
    }
    response = call(api, "POST", "/items", FINDER, json=thumb, key=new_key())
    assert code(response) == (422, "thumbnail_not_approved")


def test_thumbnail_approval_over_http_for_create_and_replace(
    api: TestClient, svc: Services
) -> None:
    token = issue_approval_token(svc.signer, FINDER.uid, b"\0\0\0", PhotoCheckResult.OK)
    photo = {"thumbnailDataUrl": "data:image/jpeg;base64,AAAA", "approvalToken": token}
    item_id = post_item(api, FINDER, **photo)
    body = api.get(url(f"/items/{item_id}")).json()
    assert body["thumbnailDataUrl"] == photo["thumbnailDataUrl"]
    assert "approvalToken" not in body
    update = {k: v for k, v in ITEM.items() if k not in {"type", "expectedDetails"}}
    update = {**update, **photo, "status": "active"}
    assert call(api, "PUT", f"/items/{item_id}", FINDER, json=update).status_code == 200
    svc.clock.advance(30 * 60 * 1000)
    expired = call(api, "PUT", f"/items/{item_id}", FINDER, json=update)
    assert code(expired) == (422, "thumbnail_not_approved")


def test_writes_need_the_client_header(api: TestClient) -> None:
    headers = {"Authorization": "Bearer test-id-token:" + FINDER.uid, "Idempotency-Key": new_key()}
    response = api.post(url("/items"), json=ITEM, headers=headers)
    assert code(response) == (403, "client_header_required")
    foreign = {**headers, **CLIENT_HEADERS, "Origin": "https://evil.example"}
    assert code(api.post(url("/items"), json=ITEM, headers=foreign)) == (403, "origin_rejected")
    assert api.get(url("/items")).json()["items"] == []


def test_owner_replaces_others_are_refused(api: TestClient) -> None:
    item_id = post_item(api, FINDER)
    update = {k: v for k, v in ITEM.items() if k not in {"type", "expectedDetails"}}
    update = {**update, "title": "Black Sony Earbuds Case", "status": "active"}
    hacked = call(api, "PUT", f"/items/{item_id}", ATTACKER, json=update)
    assert code(hacked) == (403, "forbidden")
    response = call(api, "PUT", f"/items/{item_id}", FINDER, json=update)
    assert response.status_code == 200
    assert response.json()["title"] == "Black Sony Earbuds Case"
    missing = call(api, "PUT", "/items/no-such-item", FINDER, json=update)
    assert code(missing) == (404, "not_found")


def test_returned_items_cannot_be_reactivated(api: TestClient) -> None:
    item_id = post_item(api, FINDER)
    update = {k: v for k, v in ITEM.items() if k not in {"type", "expectedDetails"}}
    returned = call(api, "PUT", f"/items/{item_id}", FINDER, json={**update, "status": "returned"})
    assert returned.status_code == 200
    back = call(api, "PUT", f"/items/{item_id}", FINDER, json={**update, "status": "active"})
    assert code(back) == (409, "invalid_state")
    assert api.get(url(f"/items/{item_id}")).json()["status"] == "returned"


def test_delete_is_owner_only(api: TestClient) -> None:
    item_id = post_item(api, FINDER)
    assert code(call(api, "DELETE", f"/items/{item_id}", ATTACKER)) == (403, "forbidden")
    response = call(api, "DELETE", f"/items/{item_id}", FINDER)
    assert (response.status_code, response.content) == (204, b"")
    assert api.get(url(f"/items/{item_id}")).status_code == 404


def test_secret_is_visible_to_the_owner_only(api: TestClient) -> None:
    item_id = post_item(api, FINDER)
    own = call(api, "GET", f"/items/{item_id}/secret", FINDER)
    assert own.json()["expectedDetails"] == ITEM["expectedDetails"]
    for other in (CLAIMANT, ATTACKER):
        assert code(call(api, "GET", f"/items/{item_id}/secret", other)) == (404, "not_found")
        put = call(
            api, "PUT", f"/items/{item_id}/secret", other, json={"expectedDetails": "Spoofed"}
        )
        assert code(put) == (404, "not_found")
    changed = call(api, "PUT", f"/items/{item_id}/secret", FINDER, json={"expectedDetails": "New"})
    assert changed.json()["expectedDetails"] == "New"


def test_my_items_lists_only_mine(api: TestClient) -> None:
    mine = post_item(api, FINDER)
    post_item(api, CLAIMANT, type="lost", expectedDetails="")
    response = call(api, "GET", "/me/items", FINDER)
    assert [item["id"] for item in response.json()["items"]] == [mine]


def test_errors_carry_the_request_id(api: TestClient) -> None:
    response = api.get(url("/items/no-such-item"))
    assert response.json()["requestId"] == response.headers["x-request-id"]
    assert response.headers["cache-control"] == "no-store"


def test_check_redact_then_post_the_item_with_its_photo(api: TestClient) -> None:
    """The whole photo path, as the client will use it."""
    files = {"photo": ("a.jpg", encoded(photo()))}
    headers = auth_headers(FINDER)
    checked = api.post(url("/photos/check"), files=files, headers=headers).json()
    form = {
        "checkToken": checked["checkToken"],
        "regions": '[{"x": 10, "y": 10, "width": 50, "height": 50}]',
        "reviewed": "true",
    }
    approved = api.post(url("/photos/redact"), files=files, data=form, headers=headers).json()
    item_id = post_item(api, FINDER, **approved)
    stored = api.get(url(f"/items/{item_id}")).json()
    assert stored["thumbnailDataUrl"] == approved["thumbnailDataUrl"]
    stolen = call(api, "POST", "/items", CLAIMANT, json={**ITEM, **approved}, key=new_key())
    assert code(stolen) == (422, "thumbnail_not_approved")
