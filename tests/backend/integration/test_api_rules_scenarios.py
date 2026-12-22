"""The 6 original security rules tests, over HTTP with three real users (Phase 5).

Ported from ``tests/firestore.rules.test.ts`` of the original FindBack. Each original
``assertSucceeds`` becomes a 2xx response and each ``assertFails`` a 4xx refusal.
Client-side forgeries the original rules had to refuse (a forged ``finderUid``, a
pre-set ``status``, a spoofed sender, a changed ``ownerUid``) cannot even be sent:
those fields are not part of any request model, so they are refused with 422.
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.backend.integration._http import (
    ANSWERS,
    ITEM,
    call,
    claim,
    code,
    decide,
    new_key,
    post_item,
    send,
    url,
)
from tests.backend.unit.policies._samples import ATTACKER, CLAIMANT, FINDER

pytestmark = pytest.mark.integration

UPDATE: dict[str, Any] = {k: v for k, v in ITEM.items() if k not in {"type", "expectedDetails"}} | {
    "status": "active"
}


def _accepted_chat(api: TestClient) -> tuple[str, str]:
    item_id = post_item(api, FINDER)
    claim_id = claim(api, CLAIMANT, item_id)
    assert decide(api, FINDER, claim_id, "accepted").status_code == 200
    return item_id, claim_id


def test_rules_original_blocks_unauthenticated_creation_and_allows_owner_crud(
    api: TestClient,
) -> None:
    """FindBack Firestore Security Rules > blocks unauthenticated item creation and
    allows owner CRUD."""
    anonymous = api.post(url("/items"), json=ITEM, headers={"Idempotency-Key": new_key()})
    assert code(anonymous) == (401, "unauthenticated")
    item_id = post_item(api, FINDER)
    assert api.get(url(f"/items/{item_id}")).status_code == 200  # public read without auth

    hacked = call(api, "PUT", f"/items/{item_id}", ATTACKER, json={**UPDATE, "title": "Hacked"})
    assert code(hacked) == (403, "forbidden")
    assert code(call(api, "DELETE", f"/items/{item_id}", ATTACKER)) == (403, "forbidden")

    retyped = call(api, "PUT", f"/items/{item_id}", FINDER, json={**UPDATE, "type": "lost"})
    assert code(retyped) == (422, "validation_failed")
    reowned = call(api, "PUT", f"/items/{item_id}", FINDER, json={**UPDATE, "ownerUid": "x"})
    assert code(reowned) == (422, "validation_failed")

    edited = call(
        api, "PUT", f"/items/{item_id}", FINDER, json={**UPDATE, "title": "Black Sony Earbuds Case"}
    )
    assert edited.status_code == 200
    assert call(api, "DELETE", f"/items/{item_id}", FINDER).status_code == 204


def test_rules_original_protects_item_secrets_for_the_owner_only(api: TestClient) -> None:
    """FindBack Firestore Security Rules > protects itemSecrets strictly for the item owner."""
    item_id = post_item(api, FINDER)
    path = f"/items/{item_id}/secret"
    assert call(api, "PUT", path, FINDER, json={"expectedDetails": "Green star"}).status_code == 200
    assert call(api, "GET", path, FINDER).json()["expectedDetails"] == "Green star"
    assert code(call(api, "GET", path, CLAIMANT)) == (404, "not_found")
    assert code(call(api, "GET", path, ATTACKER)) == (404, "not_found")
    spoofed = call(api, "PUT", path, ATTACKER, json={"expectedDetails": "Spoofed"})
    assert code(spoofed) == (404, "not_found")
    assert call(api, "GET", path, FINDER).json()["expectedDetails"] == "Green star"


def test_rules_original_enforces_claim_rules(api: TestClient) -> None:
    """FindBack Firestore Security Rules > enforces claims rules: found items only, no
    self-claim, no forged finderUid, finder-only decision."""
    found1 = post_item(api, FINDER)
    lost1 = post_item(api, CLAIMANT, type="lost", expectedDetails="")

    on_lost = call(api, "POST", f"/items/{lost1}/claims", FINDER, json=ANSWERS, key=new_key())
    assert code(on_lost) == (409, "invalid_state")
    own = call(api, "POST", f"/items/{found1}/claims", FINDER, json=ANSWERS, key=new_key())
    assert code(own) == (403, "forbidden")
    for forged in ({"finderUid": ATTACKER.uid}, {"status": "accepted"}):
        response = call(
            api,
            "POST",
            f"/items/{found1}/claims",
            CLAIMANT,
            json={**ANSWERS, **forged},
            key=new_key(),
        )
        assert code(response) == (422, "validation_failed")

    claim_id = claim(api, CLAIMANT, found1)
    assert code(call(api, "GET", f"/claims/{claim_id}", ATTACKER)) == (404, "not_found")
    assert code(decide(api, CLAIMANT, claim_id, "accepted")) == (403, "forbidden")
    assert code(decide(api, ATTACKER, claim_id, "accepted")) == (404, "not_found")

    accepted = decide(api, FINDER, claim_id, "accepted")
    assert (accepted.status_code, accepted.json()["status"]) == (200, "accepted")
    assert call(api, "GET", f"/chats/{claim_id}", FINDER).json()["status"] == "open"


def test_rules_original_restricts_messages_to_participants(api: TestClient) -> None:
    """FindBack Firestore Security Rules > restricts chat messages to participants and
    stops writes when blocked or closed."""
    _item, chat_id = _accepted_chat(api)
    assert send(api, CLAIMANT, chat_id, "Hello").status_code == 201
    assert code(call(api, "GET", f"/chats/{chat_id}", ATTACKER)) == (404, "not_found")
    assert code(call(api, "GET", f"/chats/{chat_id}/messages", ATTACKER)) == (404, "not_found")
    assert code(send(api, ATTACKER, chat_id, "Intruder message")) == (404, "not_found")

    spoofed = call(
        api,
        "POST",
        f"/chats/{chat_id}/messages",
        CLAIMANT,
        json={"text": "Spoofed sender", "senderUid": FINDER.uid},
        key=new_key(),
    )
    assert code(spoofed) == (422, "validation_failed")

    assert call(api, "POST", f"/chats/{chat_id}/block", CLAIMANT, key=new_key()).status_code == 200
    assert code(send(api, FINDER, chat_id, "Message after block")) == (409, "invalid_state")
    texts = [
        m["text"] for m in call(api, "GET", f"/chats/{chat_id}/messages", FINDER).json()["messages"]
    ]
    assert texts == ["Hello"]


def test_rules_original_returned_items_and_closed_chats_are_final(api: TestClient) -> None:
    """FindBack Firestore Security Rules > prevents reverting returned items to active and
    blocks messages on closed chats."""
    item_id, chat_id = _accepted_chat(api)
    closed = call(api, "POST", f"/chats/{chat_id}/return", FINDER, key=new_key())
    assert (closed.status_code, closed.json()["status"]) == (200, "closed")
    assert api.get(url(f"/items/{item_id}")).json()["status"] == "returned"

    revert = call(api, "PUT", f"/items/{item_id}", FINDER, json=UPDATE)
    assert code(revert) == (409, "invalid_state")

    assert code(send(api, CLAIMANT, chat_id, "Hello after close")) == (409, "invalid_state")
    assert code(send(api, FINDER, chat_id, "Reply after close")) == (409, "invalid_state")


def test_rules_original_reports_are_create_only(api: TestClient) -> None:
    """FindBack Firestore Security Rules > allows create-only reports for signed-in users
    and denies reads/updates."""
    report = {"targetType": "item", "targetId": "item1", "reason": "Suspicious listing"}
    anonymous = api.post(url("/reports"), json=report, headers={"Idempotency-Key": new_key()})
    assert code(anonymous) == (401, "unauthenticated")
    created = call(api, "POST", "/reports", CLAIMANT, json=report, key=new_key())
    assert created.status_code == 201
    report_id = created.json()["id"]
    for method in ("GET", "PUT", "DELETE"):
        assert call(api, method, f"/reports/{report_id}", CLAIMANT).status_code == 404
