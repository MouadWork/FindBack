"""End-to-end flow with real sessions (Phase 6 step 9, section 5.6).

Needs ``--only firestore,auth``. Unlike the Phase 5 flow (``test_api_e2e.py``, test
verifier and a fake clock), this one uses the app exactly as built by default: the
dev login on the Auth emulator for sign-in, the default session verifier
(firebase-admin, ``check_revoked=True``), the default lazy Firestore container, and the
real system clock (D9-5). Message order then rests on the compound
``(createdAt, id)`` cursor, which Phase 4 proves for equal timestamps.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from google.cloud import firestore

from findback_backend.main import create_app
from findback_backend.settings import Environment
from tests._factories import settings_for
from tests.backend.integration._http import ANSWERS, ITEM
from tests.backend.integration._sessions import (
    API,
    FRONTEND,
    auth_emulator,
    clears_session_cookie,
    complete_logout,
    dev_sign_in,
    log_out,
    next_second,
    send,
)

pytestmark = pytest.mark.integration
__all__ = ["auth_emulator"]  # the fixture, imported for pytest

TEXTS = ("Hi, it is mine", "Meet at the library?", "Yes, at noon")


@pytest.fixture
def client(auth_emulator: None, db: firestore.Client) -> Iterator[TestClient]:
    del auth_emulator, db  # both emulators are reset; the app builds its own clients
    with TestClient(create_app(settings_for(Environment.TEST)), follow_redirects=False) as c:
        yield c


def test_full_flow_with_real_sessions(client: TestClient) -> None:
    # 1. Three people sign in through the dev login; each gets a distinct session.
    finder = dev_sign_in(client, "Amine", "amine@example.edu")
    owner = dev_sign_in(client, "Sara", "sara@example.edu")
    stranger = dev_sign_in(client, "Youssef", "youssef@example.edu")
    uids = {send(client, "GET", "/me", c).json()["uid"] for c in (finder, owner, stranger)}
    assert len(uids) == 3

    # 2. The finder posts a found item; anyone can browse it.
    created = send(client, "POST", "/items", finder, json=ITEM)
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]
    browse = client.get(API + "/items", params={"type": "found"}).json()["items"]
    assert [i["id"] for i in browse] == [item_id]

    # 3. The owner claims it by answering the question.
    submitted = send(client, "POST", f"/items/{item_id}/claims", owner, json=ANSWERS)
    assert submitted.status_code == 201, submitted.text
    claim_id = submitted.json()["id"]

    # 4. The finder sees the answer next to the private notes and accepts.
    inbox = send(client, "GET", "/claims", finder, params={"role": "finder"}).json()["claims"]
    assert [c["id"] for c in inbox] == [claim_id]
    assert inbox[0]["answers"] == ANSWERS["answers"]
    assert inbox[0]["expectedDetails"] == ITEM["expectedDetails"]
    decision = send(
        client, "POST", f"/claims/{claim_id}/decision", finder, json={"decision": "accepted"}
    )
    assert decision.status_code == 200, decision.text
    assert decision.json()["status"] == "accepted"

    # 5-6. Both talk in the chat; the finder polls with nextCursor and merges by id.
    chats = send(client, "GET", "/chats", owner).json()["chats"]
    assert [c["id"] for c in chats] == [claim_id]
    chat_id = claim_id
    seen: dict[str, str] = {}
    cursor: str | None = None
    for sender, text in zip((owner, finder, owner), TEXTS, strict=True):
        sent = send(client, "POST", f"/chats/{chat_id}/messages", sender, json={"text": text})
        assert sent.status_code == 201, sent.text
        params = {} if cursor is None else {"after": cursor}
        page = send(client, "GET", f"/chats/{chat_id}/messages", finder, params=params)
        assert page.status_code == 200, page.text
        body = page.json()
        assert body["overlapTruncated"] is False
        assert text in [m["text"] for m in body["messages"]]  # the new message arrives
        seen.update({m["id"]: m["text"] for m in body["messages"]})
        cursor = body["nextCursor"]
    assert sorted(seen.values()) == sorted(TEXTS)
    assert len(seen) == 3  # merging by id leaves no duplicates

    # 7. The finder hands the item back: chat closed, item returned.
    returned = send(client, "POST", f"/chats/{chat_id}/return", finder)
    assert returned.status_code == 200, returned.text
    assert returned.json()["status"] == "closed"
    assert client.get(API + f"/items/{item_id}").json()["status"] == "returned"

    # 8. The owner reports the chat.
    report = {"targetType": "chat", "targetId": chat_id, "reason": "Rude messages"}
    reported = send(client, "POST", "/reports", owner, json=report)
    assert reported.status_code == 201, reported.text

    # 9. A third, signed-in user cannot see the chat or its messages: 404, not 403.
    for path in (f"/chats/{chat_id}", f"/chats/{chat_id}/messages"):
        refused = send(client, "GET", path, stranger)
        assert refused.status_code == 404, (path, refused.text)
        assert refused.json()["code"] == "not_found"

    # 10. Both participants log out (after the sign-in second: validSince resolution).
    next_second()
    finder_ticket = log_out(client, finder)
    owner_ticket = log_out(client, owner)

    # 11. Their old sessions are refused on the next API call; the stranger's still works.
    for cookie in (finder, owner):
        stale = send(client, "GET", "/me", cookie)
        assert stale.status_code == 401
        assert stale.json()["code"] == "unauthenticated"
        assert send(client, "GET", f"/chats/{chat_id}", cookie).status_code == 401
    assert send(client, "GET", "/me", stranger).status_code == 200

    # 12. Each browser completes its logout: back to the frontend, cookie cleared.
    for ticket in (finder_ticket, owner_ticket):
        done = complete_logout(client, ticket)
        assert done.status_code == 303
        assert done.headers["location"] == f"{FRONTEND}/"
        assert clears_session_cookie(done)
