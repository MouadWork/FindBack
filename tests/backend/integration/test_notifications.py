"""Notifications on the emulator: every event, IDs, duplicates, privacy and access (7.5)."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from findback_backend.domain.actor import Actor
from tests.backend.integration._http import (
    ANSWERS,
    call,
    claim,
    code,
    decide,
    new_key,
    post_item,
    send,
)
from tests.backend.integration.conftest import Services
from tests.backend.unit.policies._samples import ATTACKER, CLAIMANT, FINDER

pytestmark = pytest.mark.integration

FIELDS = {"recipientUid", "type", "refType", "refId", "itemTitle", "createdAt", "updatedAt", "read"}


def listed(api: TestClient, actor: Actor) -> list[dict[str, Any]]:
    response = call(api, "GET", "/notifications", actor)
    assert response.status_code == 200, response.text
    notes: list[dict[str, Any]] = response.json()["notifications"]
    return notes


def unread(api: TestClient, actor: Actor) -> int:
    count: int = call(api, "GET", "/notifications/unread-count", actor).json()["count"]
    return count


def stored(svc: Services) -> dict[str, dict[str, Any]]:
    return {s.id: s.to_dict() or {} for s in svc.client.collection("notifications").stream()}


def accepted_chat(api: TestClient) -> str:
    item_id = post_item(api, FINDER)
    claim_id = claim(api, CLAIMANT, item_id)
    assert decide(api, FINDER, claim_id, "accepted").status_code == 200
    return claim_id


def test_a_claim_notifies_the_finder_only(api: TestClient, svc: Services) -> None:
    item_id = post_item(api, FINDER)
    claim_id = claim(api, CLAIMANT, item_id)
    notes = listed(api, FINDER)
    assert [(n["id"], n["type"], n["refType"], n["refId"], n["read"]) for n in notes] == [
        (f"claim_received__{claim_id}", "claim_received", "claim", claim_id, False)
    ]
    assert notes[0]["itemTitle"]
    assert listed(api, CLAIMANT) == []
    assert listed(api, ATTACKER) == []
    assert unread(api, FINDER) == 1
    doc = stored(svc)[f"claim_received__{claim_id}"]
    assert set(doc) == FIELDS
    assert doc["recipientUid"] == FINDER.uid
    assert ANSWERS["answers"][0] not in str(doc)  # the claim's answer never appears


@pytest.mark.parametrize("decision", ["accepted", "rejected"])
def test_a_decision_notifies_the_claimant(api: TestClient, decision: str) -> None:
    claim_id = claim(api, CLAIMANT, post_item(api, FINDER))
    assert decide(api, FINDER, claim_id, decision).status_code == 200
    assert [(n["id"], n["type"]) for n in listed(api, CLAIMANT)] == [
        (f"claim_decided__{claim_id}", f"claim_{decision}")
    ]


def test_messages_keep_one_unread_notification_per_chat(api: TestClient, svc: Services) -> None:
    chat_id = accepted_chat(api)
    note_id = f"new_message__{chat_id}__{FINDER.uid}"
    assert send(api, CLAIMANT, chat_id, "Secret meeting point").status_code == 201
    first = stored(svc)[note_id]
    assert first["read"] is False
    assert "Secret meeting point" not in str(first)  # message text is never stored
    svc.clock.advance(1000)
    assert send(api, CLAIMANT, chat_id, "Second").status_code == 201
    second = stored(svc)[note_id]
    assert (second["createdAt"], second["updatedAt"]) == (
        first["createdAt"],
        first["updatedAt"] + 1000,
    )
    assert [n["id"] for n in listed(api, FINDER) if n["type"] == "new_message"] == [note_id]
    assert call(api, "POST", f"/notifications/{note_id}/read", FINDER).json()["read"] is True
    svc.clock.advance(1000)
    send(api, CLAIMANT, chat_id, "Third")
    again = stored(svc)[note_id]
    assert again["read"] is False
    assert again["createdAt"] == again["updatedAt"] == first["createdAt"] + 2000
    # The sender gets nothing for their own messages.
    assert not [n for n in listed(api, CLAIMANT) if n["type"] == "new_message"]


def test_a_replayed_message_adds_nothing(api: TestClient, svc: Services) -> None:
    chat_id = accepted_chat(api)
    key = new_key()
    path = f"/chats/{chat_id}/messages"
    for _ in range(2):
        assert call(api, "POST", path, CLAIMANT, json={"text": "Hi"}, key=key).status_code == 201
    before = stored(svc)
    svc.clock.advance(1000)
    call(api, "POST", path, CLAIMANT, json={"text": "Hi"}, key=key)
    assert stored(svc) == before


def test_block_notifies_the_other_participant(api: TestClient) -> None:
    chat_id = accepted_chat(api)
    assert call(api, "POST", f"/chats/{chat_id}/block", CLAIMANT, key=new_key()).status_code == 200
    blocked = [n for n in listed(api, FINDER) if n["type"] == "chat_blocked"]
    assert [(n["id"], n["refType"], n["refId"]) for n in blocked] == [
        (f"chat_blocked__{chat_id}__{FINDER.uid}", "chat", chat_id)
    ]
    assert not [n for n in listed(api, CLAIMANT) if n["type"] == "chat_blocked"]


def test_returning_through_the_chat_notifies_the_claimant(api: TestClient) -> None:
    chat_id = accepted_chat(api)
    assert call(api, "POST", f"/chats/{chat_id}/return", FINDER, key=new_key()).status_code == 200
    returned = [n for n in listed(api, CLAIMANT) if n["type"] == "item_returned"]
    assert [(n["id"], n["refId"]) for n in returned] == [(f"item_returned__{chat_id}", chat_id)]


def test_a_refused_event_writes_no_notification(api: TestClient, svc: Services) -> None:
    item_id = post_item(api, FINDER)
    own = call(api, "POST", f"/items/{item_id}/claims", FINDER, json=ANSWERS, key=new_key())
    assert own.status_code == 403
    chat_id = accepted_chat(api)
    assert code(send(api, ATTACKER, chat_id, "x")) == (404, "not_found")
    assert code(call(api, "POST", f"/chats/{chat_id}/return", CLAIMANT, key=new_key())) == (
        403,
        "forbidden",
    )
    kinds = sorted(doc["type"] for doc in stored(svc).values())
    assert kinds == ["claim_accepted", "claim_received"]


def test_only_the_recipient_can_mark_read(api: TestClient) -> None:
    claim_id = claim(api, CLAIMANT, post_item(api, FINDER))
    note_id = f"claim_received__{claim_id}"
    for stranger in (CLAIMANT, ATTACKER):
        response = call(api, "POST", f"/notifications/{note_id}/read", stranger)
        assert code(response) == (404, "not_found")
    assert code(call(api, "POST", "/notifications/missing/read", FINDER)) == (404, "not_found")
    assert code(call(api, "POST", "/notifications/a%2Fb/read", FINDER))[0] == 404
    assert call(api, "GET", "/notifications").status_code == 401
    marked = call(api, "POST", f"/notifications/{note_id}/read", FINDER)
    assert marked.status_code == 200
    assert marked.json()["read"] is True
    assert call(api, "POST", f"/notifications/{note_id}/read", FINDER).json()["read"] is True
    assert unread(api, FINDER) == 0


def test_read_all_and_newest_first(api: TestClient, svc: Services) -> None:
    first = claim(api, CLAIMANT, post_item(api, FINDER))
    svc.clock.advance(1000)
    second = claim(api, ATTACKER, post_item(api, FINDER, title="Blue scarf"))
    ids = [n["id"] for n in listed(api, FINDER)]
    assert ids == [f"claim_received__{second}", f"claim_received__{first}"]
    assert unread(api, FINDER) == 2
    response = call(api, "POST", "/notifications/read-all", FINDER)
    assert response.json() == {"count": 0}
    assert all(n["read"] for n in listed(api, FINDER))
    assert call(api, "POST", "/notifications/read-all", CLAIMANT).json() == {"count": 0}
