"""Chats and message polling over HTTP on the emulator."""

import pytest
from fastapi.testclient import TestClient

from tests.backend.integration._http import call, claim, code, decide, new_key, post_item, send
from tests.backend.integration.conftest import Services
from tests.backend.unit.policies._samples import ATTACKER, CLAIMANT, FINDER

pytestmark = pytest.mark.integration


def _chat(api: TestClient) -> tuple[str, str]:
    item_id = post_item(api, FINDER)
    claim_id = claim(api, CLAIMANT, item_id)
    assert decide(api, FINDER, claim_id, "accepted").status_code == 200
    return item_id, claim_id


def test_participants_see_the_chat_strangers_get_404(api: TestClient) -> None:
    _item, chat_id = _chat(api)
    for member in (FINDER, CLAIMANT):
        chats = call(api, "GET", "/chats", member).json()["chats"]
        assert [c["id"] for c in chats] == [chat_id]
    assert call(api, "GET", "/chats", ATTACKER).json() == {"chats": []}
    assert code(call(api, "GET", f"/chats/{chat_id}", ATTACKER)) == (404, "not_found")
    assert code(call(api, "GET", f"/chats/{chat_id}/messages", ATTACKER)) == (404, "not_found")
    assert code(send(api, ATTACKER, chat_id, "Intruder message")) == (404, "not_found")


def test_send_and_poll_with_next_cursor(api: TestClient, svc: Services) -> None:
    _item, chat_id = _chat(api)
    path = f"/chats/{chat_id}/messages"
    empty = call(api, "GET", path, CLAIMANT).json()
    assert empty == {"messages": [], "nextCursor": None, "overlapTruncated": False}
    sent = send(api, CLAIMANT, chat_id, "Hello")
    assert sent.status_code == 201
    assert sent.json()["senderUid"] == CLAIMANT.uid
    first = call(api, "GET", path, FINDER).json()
    assert [m["text"] for m in first["messages"]] == ["Hello"]
    assert first["nextCursor"] == f"{sent.json()['createdAt']}:{sent.json()['id']}"
    svc.clock.advance(1000)
    send(api, FINDER, chat_id, "Hi back")
    second = call(api, "GET", path, CLAIMANT, params={"after": first["nextCursor"]}).json()
    # The overlap holds documents *before* the cursor; none exist yet.
    assert [m["text"] for m in second["messages"]] == ["Hi back"]
    svc.clock.advance(1000)
    send(api, CLAIMANT, chat_id, "Third")
    third = call(api, "GET", path, FINDER, params={"after": second["nextCursor"]}).json()
    # "Hello" is within 30 s before the cursor: re-delivered so a late commit is never lost.
    assert [m["text"] for m in third["messages"]] == ["Hello", "Third"]
    assert third["overlapTruncated"] is False
    merged = {m["id"]: m for m in first["messages"] + second["messages"] + third["messages"]}
    assert sorted(m["text"] for m in merged.values()) == ["Hello", "Hi back", "Third"]
    unchanged = call(api, "GET", path, FINDER, params={"after": third["nextCursor"]}).json()
    assert unchanged["nextCursor"] == third["nextCursor"]
    limited = call(api, "GET", path, CLAIMANT, params={"limit": 1}).json()
    assert [m["text"] for m in limited["messages"]] == ["Hello"]


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"after": "not-a-cursor"}, (400, "invalid_request")),
        ({"after": "-5:abc"}, (400, "invalid_request")),
        ({"limit": 0}, (400, "invalid_request")),
        ({"limit": 201}, (400, "invalid_request")),
        ({"limit": "many"}, (422, "validation_failed")),
    ],
)
def test_bad_cursor_or_limit_is_refused(
    api: TestClient, params: dict[str, object], expected: tuple[int, str]
) -> None:
    _item, chat_id = _chat(api)
    response = call(api, "GET", f"/chats/{chat_id}/messages", CLAIMANT, params=params)
    assert code(response) == expected


def test_send_replay_and_key_rules(api: TestClient) -> None:
    _item, chat_id = _chat(api)
    path = f"/chats/{chat_id}/messages"
    key = new_key()
    first = call(api, "POST", path, CLAIMANT, json={"text": "Once"}, key=key)
    replay = call(api, "POST", path, CLAIMANT, json={"text": "Once"}, key=key)
    assert (first.status_code, replay.status_code) == (201, 201)
    assert replay.json() == first.json()
    assert replay.headers["idempotent-replayed"] == "true"
    no_key = call(api, "POST", path, CLAIMANT, json={"text": "x"})
    assert code(no_key) == (400, "idempotency_key_required")
    messages = call(api, "GET", path, FINDER).json()["messages"]
    assert [m["text"] for m in messages] == ["Once"]


def test_block_stops_messages(api: TestClient) -> None:
    _item, chat_id = _chat(api)
    blocked = call(api, "POST", f"/chats/{chat_id}/block", CLAIMANT, key=new_key())
    assert (blocked.status_code, blocked.json()["status"]) == (200, "blocked")
    assert blocked.json()["blockedBy"] == CLAIMANT.uid
    assert code(send(api, FINDER, chat_id, "Message after block")) == (409, "invalid_state")
    stranger = call(api, "POST", f"/chats/{chat_id}/block", ATTACKER, key=new_key())
    assert code(stranger) == (404, "not_found")


def test_return_closes_the_chat_and_returns_the_item(api: TestClient) -> None:
    item_id, chat_id = _chat(api)
    by_claimant = call(api, "POST", f"/chats/{chat_id}/return", CLAIMANT, key=new_key())
    assert code(by_claimant) == (403, "forbidden")
    key = new_key()
    closed = call(api, "POST", f"/chats/{chat_id}/return", FINDER, key=key)
    assert (closed.status_code, closed.json()["status"]) == (200, "closed")
    replay = call(api, "POST", f"/chats/{chat_id}/return", FINDER, key=key)
    assert replay.headers["idempotent-replayed"] == "true"
    assert call(api, "GET", f"/items/{item_id}").json()["status"] == "returned"
    for member in (CLAIMANT, FINDER):
        assert code(send(api, member, chat_id, "after close")) == (409, "invalid_state")


def test_missing_chat_is_404_for_every_action(api: TestClient) -> None:
    for method, path in (
        ("GET", "/chats/nope"),
        ("GET", "/chats/nope/messages"),
        ("POST", "/chats/nope/block"),
        ("POST", "/chats/nope/return"),
    ):
        response = call(api, method, path, CLAIMANT, key=new_key())
        assert code(response) == (404, "not_found"), path
