"""Notifications without Firestore: IDs, documents and the in-transaction writer (section 7.5)."""

from dataclasses import fields, replace
from typing import Any

import pytest

from findback_backend.domain.models import Notification
from findback_backend.repositories.mappers import notification_from_doc, notification_to_doc
from findback_backend.services import notifications as module
from findback_backend.services.notifications import (
    NotificationWriter,
    chat_blocked_id,
    claim_decided_id,
    claim_received_id,
    item_returned_id,
    new_message_id,
    notification_view,
    other_participant,
)
from findback_contracts.enums import ClaimStatus, NotificationRefType, NotificationType
from findback_contracts.notifications import NotificationView
from tests.backend.unit.policies._samples import (
    CLAIMANT_UID,
    FINDER_UID,
    NOW,
    chat,
    claim,
    notification,
)

SECTION_7_5_FIELDS = {
    "recipientUid", "type", "refType", "refId", "itemTitle", "createdAt", "updatedAt", "read",
}  # fmt: skip


# --- IDs -----------------------------------------------------------------------------------


def test_ids_follow_the_section_7_5_table() -> None:
    assert claim_received_id("i_u") == "claim_received__i_u"
    assert claim_decided_id("i_u") == "claim_decided__i_u"
    assert new_message_id("i_u", "u1") == "new_message__i_u__u1"
    assert chat_blocked_id("i_u", "u1") == "chat_blocked__i_u__u1"
    assert item_returned_id("i_u") == "item_returned__i_u"


def test_ids_are_deterministic_and_distinct_per_recipient() -> None:
    assert new_message_id("c", "a") == new_message_id("c", "a")
    assert new_message_id("c", "a") != new_message_id("c", "b")
    assert chat_blocked_id("c", "a") != chat_blocked_id("c", "b")


def test_other_participant() -> None:
    open_chat = chat()
    assert other_participant(open_chat, FINDER_UID) == CLAIMANT_UID
    assert other_participant(open_chat, CLAIMANT_UID) == FINDER_UID


# --- documents -----------------------------------------------------------------------------


def test_documents_hold_exactly_the_documented_fields() -> None:
    doc = notification_to_doc(notification())
    assert set(doc) == SECTION_7_5_FIELDS
    assert notification_from_doc("x", doc) == replace(notification(), id="x")


def test_the_domain_record_has_no_private_field() -> None:
    names = {f.name for f in fields(Notification)}
    for private in ("answers", "expected_details", "text", "claimant_name", "email"):
        assert private not in names


def test_lenient_reading() -> None:
    doc = notification_to_doc(notification())
    del doc["read"], doc["itemTitle"]
    read = notification_from_doc("x", doc | {"extra": 1})
    assert read is not None
    assert (read.read, read.item_title) == (False, "")
    assert notification_from_doc("x", doc | {"itemTitle": 5}) is not None


@pytest.mark.parametrize(
    "broken",
    [{"read": "yes"}, {"type": "other"}, {"refType": 3}, {"recipientUid": None},
     {"createdAt": True}],
)  # fmt: skip
def test_unreadable_documents_read_as_missing(broken: dict[str, Any]) -> None:
    assert notification_from_doc("x", notification_to_doc(notification()) | broken) is None
    assert notification_from_doc("x", None) is None


def test_view_is_the_public_shape() -> None:
    view = notification_view(notification())
    assert isinstance(view, NotificationView)
    assert set(view.model_dump(by_alias=True)) == {"id"} | SECTION_7_5_FIELDS - {"recipientUid"}


# --- the writer, with a recording repository ------------------------------------------------


class Recorder:
    def __init__(self, stored: Notification | None = None) -> None:
        self.stored = stored
        self.calls: list[tuple[str, Any]] = []

    def put(self, _tx: object, notification: Notification) -> None:
        self.calls.append(("put", notification))

    def touch(self, _tx: object, notification_id: str, updated_at: int) -> None:
        self.calls.append(("touch", (notification_id, updated_at)))

    def get(self, notification_id: str, _tx: object = None) -> Notification | None:
        self.calls.append(("get", notification_id))
        return self.stored


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    rec = Recorder()
    monkeypatch.setattr(module, "NotificationRepository", lambda _client: rec)
    return rec


def _put(recorder: Recorder) -> Notification:
    kind, value = recorder.calls[-1]
    assert kind == "put"
    assert isinstance(value, Notification)
    return value


TX = object()


def test_claim_received_goes_to_the_finder(recorder: Recorder) -> None:
    pending = claim()
    NotificationWriter(None).claim_received(TX, pending, NOW)  # type: ignore[arg-type]
    written = _put(recorder)
    assert written.id == f"claim_received__{pending.id}"
    assert written.recipient_uid == FINDER_UID
    assert (written.type, written.ref_type, written.ref_id) == (
        NotificationType.CLAIM_RECEIVED, NotificationRefType.CLAIM, pending.id,
    )  # fmt: skip
    assert (written.item_title, written.created_at, written.read) == (
        pending.item_title,
        NOW,
        False,
    )


@pytest.mark.parametrize(
    ("status", "kind"),
    [(ClaimStatus.ACCEPTED, NotificationType.CLAIM_ACCEPTED),
     (ClaimStatus.REJECTED, NotificationType.CLAIM_REJECTED)],
)  # fmt: skip
def test_claim_decided_goes_to_the_claimant(
    recorder: Recorder, status: ClaimStatus, kind: NotificationType
) -> None:
    decided = claim(status=status)
    NotificationWriter(None).claim_decided(TX, decided, NOW)  # type: ignore[arg-type]
    written = _put(recorder)
    assert (written.id, written.recipient_uid, written.type) == (
        f"claim_decided__{decided.id}", CLAIMANT_UID, kind,
    )  # fmt: skip


@pytest.mark.parametrize(("sender", "recipient"), [(FINDER_UID, CLAIMANT_UID),
                                                   (CLAIMANT_UID, FINDER_UID)])  # fmt: skip
def test_a_first_message_creates_an_unread_notification(
    recorder: Recorder, sender: str, recipient: str
) -> None:
    open_chat = chat()
    writer = NotificationWriter(None)  # type: ignore[arg-type]
    current = writer.message_state(TX, open_chat, sender)  # type: ignore[arg-type]
    assert recorder.calls == [("get", f"new_message__{open_chat.id}__{recipient}")]
    writer.new_message(TX, open_chat, sender, current, NOW)  # type: ignore[arg-type]
    written = _put(recorder)
    assert (written.recipient_uid, written.type, written.ref_type, written.ref_id) == (
        recipient, NotificationType.NEW_MESSAGE, NotificationRefType.CHAT, open_chat.id,
    )  # fmt: skip
    assert not written.read


def test_an_unread_message_notification_is_only_touched(recorder: Recorder) -> None:
    open_chat = chat()
    unread = Notification(
        new_message_id(open_chat.id, FINDER_UID), FINDER_UID, NotificationType.NEW_MESSAGE,
        NotificationRefType.CHAT, open_chat.id, "t", NOW, NOW, read=False,
    )  # fmt: skip
    NotificationWriter(None).new_message(TX, open_chat, CLAIMANT_UID, unread, NOW + 5)  # type: ignore[arg-type]
    assert recorder.calls == [("touch", (unread.id, NOW + 5))]


def test_a_read_message_notification_becomes_unread_again(recorder: Recorder) -> None:
    open_chat = chat()
    seen = Notification(
        new_message_id(open_chat.id, FINDER_UID), FINDER_UID, NotificationType.NEW_MESSAGE,
        NotificationRefType.CHAT, open_chat.id, "t", NOW, NOW + 1, read=True,
    )  # fmt: skip
    NotificationWriter(None).new_message(TX, open_chat, CLAIMANT_UID, seen, NOW + 9)  # type: ignore[arg-type]
    written = _put(recorder)
    assert (written.id, written.read, written.created_at, written.updated_at) == (
        seen.id, False, NOW + 9, NOW + 9,
    )  # fmt: skip


def test_chat_blocked_goes_to_the_other_participant(recorder: Recorder) -> None:
    open_chat = chat()
    NotificationWriter(None).chat_blocked(TX, open_chat, CLAIMANT_UID, NOW)  # type: ignore[arg-type]
    written = _put(recorder)
    assert (written.id, written.recipient_uid, written.type) == (
        f"chat_blocked__{open_chat.id}__{FINDER_UID}", FINDER_UID, NotificationType.CHAT_BLOCKED,
    )  # fmt: skip


def test_item_returned_goes_to_the_claimant(recorder: Recorder) -> None:
    open_chat = chat()
    NotificationWriter(None).item_returned(TX, open_chat, NOW)  # type: ignore[arg-type]
    written = _put(recorder)
    assert (written.id, written.recipient_uid, written.type, written.ref_type) == (
        f"item_returned__{open_chat.id}", CLAIMANT_UID, NotificationType.ITEM_RETURNED,
        NotificationRefType.CHAT,
    )  # fmt: skip
