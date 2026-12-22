"""End-to-end flow over HTTP (Phase 5 acceptance): post, claim, accept, chat, poll,
return, report. Every step goes through the real app, middleware and emulator."""

import pytest
from fastapi.testclient import TestClient

from tests.backend.integration._http import ANSWERS, ITEM, call, new_key, send, url
from tests.backend.integration.conftest import Services
from tests.backend.unit.policies._samples import CLAIMANT, FINDER

pytestmark = pytest.mark.integration


def test_full_flow(api: TestClient, svc: Services) -> None:
    # The finder posts a found item; anyone can browse it.
    created = call(api, "POST", "/items", FINDER, json=ITEM, key=new_key())
    assert created.status_code == 201
    item_id = created.json()["id"]
    browse = api.get(url("/items"), params={"type": "found"}).json()["items"]
    assert [i["id"] for i in browse] == [item_id]

    # The claimant answers the ownership question.
    submitted = call(api, "POST", f"/items/{item_id}/claims", CLAIMANT, json=ANSWERS, key=new_key())
    assert submitted.status_code == 201
    claim_id = submitted.json()["id"]

    # The finder compares the answer with the private notes and accepts.
    inbox = call(api, "GET", "/claims", FINDER, params={"role": "finder"}).json()["claims"]
    assert inbox[0]["answers"] == ANSWERS["answers"]
    assert inbox[0]["expectedDetails"] == ITEM["expectedDetails"]
    decision = call(
        api,
        "POST",
        f"/claims/{claim_id}/decision",
        FINDER,
        json={"decision": "accepted"},
        key=new_key(),
    )
    assert decision.json()["status"] == "accepted"

    # Both talk in the chat; polling follows nextCursor and merges by id.
    chat_id = call(api, "GET", "/chats", CLAIMANT).json()["chats"][0]["id"]
    assert chat_id == claim_id
    seen: dict[str, str] = {}
    cursor: str | None = None
    for sender, text in (
        (CLAIMANT, "Hi, it is mine"),
        (FINDER, "Meet at the library?"),
        (CLAIMANT, "Yes"),
    ):
        svc.clock.advance(500)
        assert send(api, sender, chat_id, text).status_code == 201
        params = {} if cursor is None else {"after": cursor}
        page = call(api, "GET", f"/chats/{chat_id}/messages", FINDER, params=params).json()
        assert page["overlapTruncated"] is False
        seen.update({m["id"]: m["text"] for m in page["messages"]})
        cursor = page["nextCursor"]
    assert sorted(seen.values()) == sorted(["Hi, it is mine", "Meet at the library?", "Yes"])

    # The finder hands the item back: chat closed, item returned, in one transaction.
    returned = call(api, "POST", f"/chats/{chat_id}/return", FINDER, key=new_key())
    assert returned.json()["status"] == "closed"
    assert api.get(url(f"/items/{item_id}")).json()["status"] == "returned"
    assert api.get(url("/items")).json()["items"] == []  # default filter: active only

    # Either side can still report the chat.
    report = {"targetType": "chat", "targetId": chat_id, "reason": "Rude messages"}
    assert call(api, "POST", "/reports", CLAIMANT, json=report, key=new_key()).status_code == 201
