"""Account export and deletion against the real emulators (amendment AD1, decision Q2).

Needs ``--only firestore,auth``. Three people sign in through the dev login, so every
session passed the real chain, and the app runs with its defaults: firebase-admin
against the Auth emulator for revocation and deletion, and the Firestore emulator.

Sara is the person who leaves. Amine found her item and chatted with her; Youssef
has a post she claimed but did not hear back about yet.
"""

import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from google.cloud import firestore

from findback_backend.main import create_app
from findback_backend.services.notifications import claim_received_id
from findback_backend.settings import Environment
from findback_contracts.account import DELETED_ACCOUNT_NAME, DELETED_ACCOUNT_UID
from tests._factories import settings_for
from tests.backend.integration._http import ANSWERS, ITEM
from tests.backend.integration._sessions import (
    API,
    auth_emulator,
    clears_session_cookie,
    complete_logout,
    dev_sign_in,
    next_second,
    send,
)

pytestmark = pytest.mark.integration
__all__ = ["auth_emulator"]  # the fixture, imported for pytest

CONFIRM = {"confirmation": "DELETE"}
SARA_SAYS = "It is mine, the case has a green star"
AMINE_SAYS = "Great, meet me at the library at noon"
LOST = {
    **ITEM,
    "type": "lost",
    "title": "Blue Water Bottle",
    "category": "other",
    "color": "blue",
    "description": "Lost a blue bottle with a dent near the gym.",
    "questions": [],
    "expectedDetails": "Initials S.K. scratched under the base.",
}


@pytest.fixture
def client(auth_emulator: None, db: firestore.Client) -> Iterator[TestClient]:
    del auth_emulator, db  # both emulators are reset; the app builds its own clients
    with TestClient(create_app(settings_for(Environment.TEST)), follow_redirects=False) as c:
        yield c


def created(response: object) -> str:
    assert response.status_code == 201, response.text  # type: ignore[attr-defined]
    item_id: str = response.json()["id"]  # type: ignore[attr-defined]
    return item_id


class World:
    """The documents a deletion must handle, built through the real API."""

    def __init__(self, client: TestClient) -> None:
        self.amine = dev_sign_in(client, "Amine", "amine@example.edu")
        self.sara = dev_sign_in(client, "Sara", "sara@example.edu")
        self.youssef = dev_sign_in(client, "Youssef", "youssef@example.edu")
        self.uid = {
            name: send(client, "GET", "/me", cookie).json()["uid"]
            for name, cookie in (
                ("amine", self.amine),
                ("sara", self.sara),
                ("youssef", self.youssef),
            )
        }
        self.amine_item = created(send(client, "POST", "/items", self.amine, json=ITEM))
        self.youssef_item = created(send(client, "POST", "/items", self.youssef, json=ITEM))
        self.sara_item = created(send(client, "POST", "/items", self.sara, json=LOST))
        path = f"/items/{self.amine_item}/claims"
        self.accepted_claim = created(send(client, "POST", path, self.sara, json=ANSWERS))
        path = f"/items/{self.youssef_item}/claims"
        self.pending_claim = created(send(client, "POST", path, self.sara, json=ANSWERS))
        decision = send(
            client,
            "POST",
            f"/claims/{self.accepted_claim}/decision",
            self.amine,
            json={"decision": "accepted"},
        )
        assert decision.status_code == 200, decision.text
        self.chat = self.accepted_claim
        for cookie, text in ((self.sara, SARA_SAYS), (self.amine, AMINE_SAYS)):
            sent = send(client, "POST", f"/chats/{self.chat}/messages", cookie, json={"text": text})
            assert sent.status_code == 201, sent.text
        report = {"targetType": "chat", "targetId": self.chat, "reason": "Testing reports"}
        assert send(client, "POST", "/reports", self.sara, json=report).status_code == 201


def stored(db: firestore.Client, collection: str, doc_id: str) -> dict[str, object] | None:
    snapshot = db.collection(collection).document(doc_id).get()
    return snapshot.to_dict() if snapshot.exists else None


def where(db: firestore.Client, collection: str, field: str, value: str) -> list[dict[str, object]]:
    query = db.collection(collection).where(filter=firestore.FieldFilter(field, "==", value))
    return [snapshot.to_dict() or {} for snapshot in query.stream()]


def test_export_holds_the_users_own_data_and_nobody_elses(client: TestClient) -> None:
    world = World(client)
    response = send(client, "GET", "/me/export", world.sara)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    export = response.json()
    assert export["profile"] == {"uid": world.uid["sara"], "displayName": "Sara"}
    assert [item["id"] for item in export["items"]] == [world.sara_item]
    assert [s["expectedDetails"] for s in export["itemSecrets"]] == [LOST["expectedDetails"]]
    claims = {claim["id"]: claim for claim in export["claimsMade"]}
    assert set(claims) == {world.accepted_claim, world.pending_claim}
    assert claims[world.accepted_claim]["answers"] == ANSWERS["answers"]
    (chat,) = export["chats"]
    assert chat["chat"]["id"] == world.chat
    assert [m["text"] for m in chat["myMessages"]] == [SARA_SAYS]
    assert {n["type"] for n in export["notifications"]} >= {"claim_accepted", "new_message"}
    assert [r["targetId"] for r in export["reportsFiled"]] == [world.chat]
    text = json.dumps(export)
    # Nothing of anyone else: not Amine's message, not his private proof notes.
    assert AMINE_SAYS not in text
    assert ITEM["expectedDetails"] not in text
    assert world.uid["youssef"] not in text


def test_deletion_removes_her_data_and_keeps_the_others_side(
    client: TestClient, db: firestore.Client
) -> None:
    world = World(client)
    sara = world.uid["sara"]
    next_second()  # validSince has one-second resolution
    response = send(client, "POST", "/me/delete", world.sara, json=CONFIRM)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["itemsDeleted"] == 1
    assert body["claimsDeleted"] == 1
    assert body["claimsAnonymised"] == 1
    assert body["chatsClosed"] == 1
    assert body["messagesAnonymised"] == 1
    assert body["notificationsDeleted"] >= 2
    assert body["reportsAnonymised"] == 1
    assert clears_session_cookie(complete_logout(client, body["ticket"]))

    # Her session is over, on every device.
    assert send(client, "GET", "/me", world.sara).status_code == 401

    # Deleted: her post and its private notes, her pending claim and Youssef's notice of it.
    assert stored(db, "items", world.sara_item) is None
    assert stored(db, "itemSecrets", world.sara_item) is None
    assert stored(db, "claims", world.pending_claim) is None
    assert stored(db, "notifications", claim_received_id(world.pending_claim)) is None
    assert where(db, "notifications", "recipientUid", sara) == []
    assert where(db, "idempotencyRecords", "uid", sara) == []

    # Anonymised: no document anywhere still names her.
    for collection, field in (
        ("items", "ownerUid"),
        ("claims", "claimantUid"),
        ("claims", "finderUid"),
        ("reports", "reporterUid"),
    ):
        assert where(db, collection, field, sara) == [], collection
    chat_query = db.collection("chats").where(
        filter=firestore.FieldFilter("participants", "array_contains", sara)
    )
    assert list(chat_query.stream()) == []
    claim = stored(db, "claims", world.accepted_claim)
    assert claim is not None
    assert claim["claimantUid"] == DELETED_ACCOUNT_UID
    assert claim["claimantName"] == DELETED_ACCOUNT_NAME
    assert claim["answers"] == []

    # Amine keeps the conversation, read-only, and sees why.
    chats = send(client, "GET", "/chats", world.amine).json()["chats"]
    assert [c["id"] for c in chats] == [world.chat]
    assert chats[0]["status"] == "blocked"
    assert chats[0]["blockedBy"] == DELETED_ACCOUNT_UID
    assert chats[0]["claimantUid"] == DELETED_ACCOUNT_UID
    page = send(client, "GET", f"/chats/{world.chat}/messages", world.amine).json()
    senders = {m["text"]: m["senderUid"] for m in page["messages"]}
    assert senders == {SARA_SAYS: DELETED_ACCOUNT_UID, AMINE_SAYS: world.uid["amine"]}
    refused = send(client, "POST", f"/chats/{world.chat}/messages", world.amine, json={"text": "?"})
    assert refused.status_code >= 400
    inbox = send(client, "GET", "/claims", world.amine, params={"role": "finder"}).json()
    assert [(c["claimantName"], c["answers"]) for c in inbox["claims"]] == [
        (DELETED_ACCOUNT_NAME, [])
    ]

    # Other people's posts are untouched.
    assert client.get(API + f"/items/{world.amine_item}").status_code == 200
    assert client.get(API + f"/items/{world.youssef_item}").status_code == 200
    assert send(client, "GET", "/me", world.youssef).status_code == 200


def test_the_sign_in_record_is_gone_and_a_new_sign_in_is_a_new_account(
    client: TestClient,
) -> None:
    sara = dev_sign_in(client, "Sara", "sara@example.edu")
    old_uid = send(client, "GET", "/me", sara).json()["uid"]
    next_second()
    assert send(client, "POST", "/me/delete", sara, json=CONFIRM).status_code == 200
    again = dev_sign_in(client, "Sara", "sara@example.edu")
    new_uid = send(client, "GET", "/me", again).json()["uid"]
    assert new_uid != old_uid  # the same email would map to the same user if it still existed
    export = send(client, "GET", "/me/export", again).json()
    assert export["items"] == []
    assert export["chats"] == []
    # Deleting an account that has nothing is fine too.
    next_second()
    repeated = send(client, "POST", "/me/delete", again, json=CONFIRM)
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["itemsDeleted"] == 0


def test_a_finder_who_leaves_keeps_the_claimants_side(
    client: TestClient, db: firestore.Client
) -> None:
    world = World(client)
    next_second()
    assert send(client, "POST", "/me/delete", world.amine, json=CONFIRM).status_code == 200
    assert stored(db, "items", world.amine_item) is None
    claim = stored(db, "claims", world.accepted_claim)
    assert claim is not None
    assert claim["finderUid"] == DELETED_ACCOUNT_UID
    assert claim["claimantUid"] == world.uid["sara"]
    params = {"role": "claimant"}
    mine = send(client, "GET", "/claims", world.sara, params=params).json()["claims"]
    assert {c["id"] for c in mine} == {world.accepted_claim, world.pending_claim}
    chats = send(client, "GET", "/chats", world.sara).json()["chats"]
    assert chats[0]["finderUid"] == DELETED_ACCOUNT_UID
    assert chats[0]["status"] == "blocked"


def test_deletion_needs_the_exact_word(client: TestClient, db: firestore.Client) -> None:
    sara = dev_sign_in(client, "Sara", "sara@example.edu")
    item = created(send(client, "POST", "/items", sara, json=LOST))
    for body in ({}, {"confirmation": "delete"}, {"confirmation": "yes"}):
        assert send(client, "POST", "/me/delete", sara, json=body).status_code == 422
    assert stored(db, "items", item) is not None
    assert send(client, "GET", "/me", sara).status_code == 200
