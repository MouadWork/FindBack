"""API client calls for claims, item edits, deletion and proof notes (mocked transport)."""

import json

import httpx
import pytest

from findback_contracts.enums import ClaimDecision, ClaimStatus, ItemCategory, ItemStatus
from findback_contracts.items import ItemUpdateRequest
from findback_frontend.api_client import BAD_RESPONSE, ApiError
from tests.frontend.fake_backend import FakeBackend, claim, error, item


def update(**fields: object) -> ItemUpdateRequest:
    values: dict[str, object] = {
        "title": "Blue bottle",
        "category": ItemCategory.OTHER,
        "color": "Blue",
        "description": "A metal bottle.",
        "campus_area": "Gym",
        "date": "2026-12-11",
        "status": ItemStatus.ACTIVE,
    }
    return ItemUpdateRequest.model_validate(values | fields)


def test_submit_claim_sends_answers_and_the_idempotency_key() -> None:
    backend = FakeBackend(items=[item("b", type="found")])
    with backend.client("s") as api:
        assert api.submit_claim("b", ["Red", "A keyring"], "key-0123456789abcdef") == "b_u1"
    sent = backend.last("POST", "/items/b/claims")
    assert json.loads(sent.content) == {"answers": ["Red", "A keyring"]}
    assert sent.headers["idempotency-key"] == "key-0123456789abcdef"
    assert sent.headers["authorization"] == "Bearer s"


def test_item_ids_are_escaped_in_paths() -> None:
    backend = FakeBackend()
    with backend.client("s") as api:
        api.submit_claim("a/../x", [], "key-0123456789abcdef")
    assert backend.requests[-1].url.raw_path.endswith(b"/items/a%2F..%2Fx/claims")


def test_claim_lists_use_the_role_parameter() -> None:
    backend = FakeBackend(
        my_claims=[claim("b_u1", "b")],
        received=[claim("c_u2", "c", answers=["Red"], expectedDetails="Scratch on the back")],
    )
    with backend.client("s") as api:
        mine = api.my_claims()
        received = api.claims_received()
    assert [c.id for c in mine] == ["b_u1"]
    assert received[0].expected_details == "Scratch on the back"
    roles = [r.url.params["role"] for r in backend.requests if r.url.path.endswith("/claims")]
    assert roles == ["claimant", "finder"]


def test_decide_claim_sends_the_decision() -> None:
    backend = FakeBackend(received=[claim("c_u2", "c")])
    with backend.client("s") as api:
        result = api.decide_claim("c_u2", ClaimDecision.REJECTED, "key-0123456789abcdef")
    assert result.status is ClaimStatus.REJECTED
    sent = backend.last("POST", "/claims/c_u2/decision")
    assert json.loads(sent.content) == {"decision": "rejected"}
    assert sent.headers["idempotency-key"] == "key-0123456789abcdef"


def test_update_item_is_a_full_replace_without_thumbnail_fields() -> None:
    backend = FakeBackend(items=[item("a")])
    with backend.client("s") as api:
        saved = api.update_item("a", update(questions=["Brand?"]))
    assert saved.title == "Blue bottle"
    body = json.loads(backend.last("PUT", "/items/a").content)
    assert body["campusArea"] == "Gym"
    assert body["status"] == "active"
    assert body["questions"] == ["Brand?"]
    assert "thumbnailDataUrl" not in body
    assert "approvalToken" not in body


def test_delete_item_accepts_an_empty_204() -> None:
    backend = FakeBackend(items=[item("a")])
    with backend.client("s") as api:
        api.delete_item("a")
    assert backend.items == []


def test_secret_read_and_write() -> None:
    backend = FakeBackend(items=[item("b", type="found")], secrets={"b": "Old note"})
    with backend.client("s") as api:
        assert api.item_secret("b").expected_details == "Old note"
        assert api.update_item_secret("b", "Scratch").expected_details == "Scratch"
    assert json.loads(backend.last("PUT", "/items/b/secret").content) == {
        "expectedDetails": "Scratch"
    }


@pytest.mark.parametrize(
    ("call", "reply", "code"),
    [
        ("submit", error(409, "claim_exists"), "claim_exists"),
        ("decide", error(409, "invalid_state"), "invalid_state"),
        ("delete", error(403, "forbidden"), "forbidden"),
        ("mine", httpx.Response(200, json={"claims": [{"no": "id"}]}), BAD_RESPONSE),
    ],
)
def test_refusals_become_api_errors(call: str, reply: httpx.Response, code: str) -> None:
    backend = FakeBackend(
        fail={
            "POST /items/b/claims": reply,
            "POST /claims/c/decision": reply,
            "DELETE /items/a": reply,
            "GET /claims": reply,
        }
    )
    with backend.client("s") as api:
        calls = {
            "submit": lambda: api.submit_claim("b", [], "key-0123456789abcdef"),
            "decide": lambda: api.decide_claim("c", ClaimDecision.ACCEPTED, "key-0123456789abcdef"),
            "delete": lambda: api.delete_item("a"),
            "mine": api.my_claims,
        }
        with pytest.raises(ApiError) as raised:
            calls[call]()
    assert raised.value.code == code
