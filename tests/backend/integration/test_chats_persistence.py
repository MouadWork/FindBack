"""Chat service against the emulator: list, messages, block, return."""

import pytest

from findback_backend.domain.actor import Actor
from findback_backend.policies.decision import DenyReason
from findback_backend.repositories.chats import ChatRepository
from findback_backend.repositories.items import ItemRepository
from findback_backend.services.errors import ServiceError
from findback_contracts.chats import MessageCreateRequest
from findback_contracts.enums import ChatStatus, ItemStatus
from tests.backend.integration._flows import (
    ATTACKER,
    CLAIMANT,
    FINDER,
    accepted_chat,
    item_request,
    key,
)
from tests.backend.integration.conftest import Services

pytestmark = pytest.mark.integration


def _send(svc: Services, actor: Actor, chat_id: str, text: str = "Hi!") -> str:
    return svc.chats.send(actor, chat_id, MessageCreateRequest(text=text), key()).response.id


def test_list_and_view_are_participants_only(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    assert [c.id for c in svc.chats.list(FINDER).chats] == [chat_id]
    assert [c.id for c in svc.chats.list(CLAIMANT).chats] == [chat_id]
    assert svc.chats.list(ATTACKER).chats == []
    with pytest.raises(ServiceError) as info:
        svc.chats.get(ATTACKER, chat_id)
    assert info.value.reason is DenyReason.NOT_FOUND


def test_messages_are_sent_and_paged_oldest_first(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    sent = []
    for n in range(3):
        svc.clock.advance(1000)
        sent.append(_send(svc, FINDER if n % 2 else CLAIMANT, chat_id, f"message {n}"))
    page = svc.chats.messages(CLAIMANT, chat_id).messages
    assert [m.id for m in page] == sent
    assert [m.sender_uid for m in page] == [CLAIMANT.uid, FINDER.uid, CLAIMANT.uid]
    first = f"{page[0].created_at}:{page[0].id}"
    after_first = svc.chats.messages(FINDER, chat_id, after=first, limit=1)
    assert [m.id for m in after_first.messages] == [sent[1]]
    # Sending doesn't change the chat document (original sendChatMessage).
    chat = ChatRepository(svc.client).get(chat_id)
    assert chat is not None
    assert chat.updated_at < page[0].created_at


@pytest.mark.parametrize(
    ("after", "limit"),
    [
        (None, 0),
        (None, 201),
        ("1000:abc", 0),
        ("", 10),
        ("1000", 10),
        ("-1:abc", 10),
        ("01:abc", 10),
        ("1000:", 10),
        ("1000:a/b", 10),
        ("1000:__x__", 10),
        ("12345678901234567:abc", 10),
    ],
)
def test_message_page_bounds_and_cursor_format(
    svc: Services, after: str | None, limit: int
) -> None:
    _, chat_id = accepted_chat(svc)
    with pytest.raises(ServiceError) as info:
        svc.chats.messages(FINDER, chat_id, after=after, limit=limit)
    assert info.value.reason is DenyReason.INVALID_REQUEST


def test_outsider_cannot_read_or_send(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    with pytest.raises(ServiceError) as info:
        svc.chats.messages(ATTACKER, chat_id)
    assert info.value.reason is DenyReason.NOT_FOUND
    with pytest.raises(ServiceError) as info:
        _send(svc, ATTACKER, chat_id)
    assert info.value.reason is DenyReason.NOT_FOUND
    assert svc.chats.messages(FINDER, chat_id).messages == []


def test_blocked_chat_refuses_messages(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    blocked = svc.chats.block(CLAIMANT, chat_id, key()).response
    assert (blocked.status, blocked.blocked_by) == (ChatStatus.BLOCKED, CLAIMANT.uid)
    for actor in (FINDER, CLAIMANT):
        with pytest.raises(ServiceError) as info:
            _send(svc, actor, chat_id)
        assert info.value.reason is DenyReason.INVALID_STATE
    with pytest.raises(ServiceError) as info:
        svc.chats.block(FINDER, chat_id, key())
    assert info.value.reason is DenyReason.INVALID_STATE


def test_outsider_cannot_block(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    with pytest.raises(ServiceError) as info:
        svc.chats.block(ATTACKER, chat_id, key())
    assert info.value.reason is DenyReason.NOT_FOUND
    chat = ChatRepository(svc.client).get(chat_id)
    assert chat is not None
    assert chat.status is ChatStatus.OPEN


def test_return_closes_chat_and_marks_item_returned(svc: Services) -> None:
    item_id, chat_id = accepted_chat(svc)
    svc.clock.advance(1000)
    closed = svc.chats.mark_returned(FINDER, chat_id, key()).response
    assert closed.status is ChatStatus.CLOSED
    item = ItemRepository(svc.client).get(item_id)
    assert item is not None
    assert (item.status, item.updated_at) == (ItemStatus.RETURNED, svc.clock.now_ms())
    with pytest.raises(ServiceError) as info:
        _send(svc, CLAIMANT, chat_id)
    assert info.value.reason is DenyReason.INVALID_STATE


def test_return_with_deleted_item_closes_chat_only(svc: Services) -> None:
    item_id, chat_id = accepted_chat(svc)
    svc.items.delete(FINDER, item_id)
    closed = svc.chats.mark_returned(FINDER, chat_id, key()).response
    assert closed.status is ChatStatus.CLOSED
    assert ItemRepository(svc.client).get(item_id) is None


@pytest.mark.parametrize(
    ("actor", "reason"),
    [(CLAIMANT, DenyReason.FORBIDDEN), (ATTACKER, DenyReason.NOT_FOUND)],
)
def test_only_finder_marks_returned(svc: Services, actor: Actor, reason: DenyReason) -> None:
    item_id, chat_id = accepted_chat(svc)
    with pytest.raises(ServiceError) as info:
        svc.chats.mark_returned(actor, chat_id, key())
    assert info.value.reason is reason
    chat = ChatRepository(svc.client).get(chat_id)
    item = ItemRepository(svc.client).get(item_id)
    assert chat is not None
    assert chat.status is ChatStatus.OPEN
    assert item is not None
    assert item.status is ItemStatus.ACTIVE


def test_return_refuses_item_owned_by_someone_else(svc: Services) -> None:
    item_id, chat_id = accepted_chat(svc)
    # A damaged chat pointing at another user's item: the whole return is refused.
    other = svc.items.create(CLAIMANT, item_request(type="lost"), key()).response.id
    svc.client.collection("chats").document(chat_id).update({"itemId": other})
    with pytest.raises(ServiceError) as info:
        svc.chats.mark_returned(FINDER, chat_id, key())
    assert info.value.reason is DenyReason.FORBIDDEN
    chat = ChatRepository(svc.client).get(chat_id)
    assert chat is not None
    assert chat.status is ChatStatus.OPEN
    item = ItemRepository(svc.client).get(item_id)
    assert item is not None
    assert item.status is ItemStatus.ACTIVE


def test_block_replay_returns_same_result_without_second_write(svc: Services) -> None:
    """#2."""
    _, chat_id = accepted_chat(svc)
    k = key()
    first = svc.chats.block(CLAIMANT, chat_id, k)
    svc.clock.advance(1000)
    again = svc.chats.block(CLAIMANT, chat_id, k)
    assert again.replayed
    assert again.response == first.response
    chat = ChatRepository(svc.client).get(chat_id)
    assert chat is not None
    assert chat.updated_at == first.response.updated_at  # no second write


def test_mark_returned_replay_returns_same_result(svc: Services) -> None:
    """#3."""
    item_id, chat_id = accepted_chat(svc)
    k = key()
    first = svc.chats.mark_returned(FINDER, chat_id, k)
    svc.clock.advance(1000)
    again = svc.chats.mark_returned(FINDER, chat_id, k)
    assert again.replayed
    assert again.response == first.response
    item = ItemRepository(svc.client).get(item_id)
    assert item is not None
    assert item.updated_at == first.response.updated_at
    # Without the key, a second return is refused: the chat is no longer open.
    with pytest.raises(ServiceError) as info:
        svc.chats.mark_returned(FINDER, chat_id, key())
    assert info.value.reason is DenyReason.INVALID_STATE


@pytest.mark.parametrize("operation", ["block", "return"])
@pytest.mark.parametrize("chat_id", ["missing", "a/b", "__x__"])
def test_block_or_return_missing_chat_is_not_found(
    svc: Services, operation: str, chat_id: str
) -> None:
    """#4 and #5."""
    action = svc.chats.block if operation == "block" else svc.chats.mark_returned
    with pytest.raises(ServiceError) as info:
        action(FINDER, chat_id, key())
    assert info.value.reason is DenyReason.NOT_FOUND
    assert list(svc.client.collection("idempotencyRecords").stream()) == []


def test_status_updates_keep_unknown_and_legacy_fields(svc: Services) -> None:
    """Audit L2: block, return and the item step update only the fields they change."""
    item_id, chat_id = accepted_chat(svc)
    svc.client.collection("chats").document(chat_id).update({"legacyNote": "kept"})
    svc.client.collection("items").document(item_id).update({"legacyNote": "kept"})
    svc.chats.mark_returned(FINDER, chat_id, key())
    chat_doc = svc.client.collection("chats").document(chat_id).get().to_dict()
    item_doc = svc.client.collection("items").document(item_id).get().to_dict()
    assert chat_doc is not None
    assert item_doc is not None
    assert (chat_doc["legacyNote"], chat_doc["status"]) == ("kept", "closed")
    assert "blockedBy" not in chat_doc
    assert (item_doc["legacyNote"], item_doc["status"]) == ("kept", "returned")
    assert item_doc["updatedAt"] == chat_doc["updatedAt"] == svc.clock.now_ms()


def test_block_update_keeps_unknown_fields(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    svc.client.collection("chats").document(chat_id).update({"legacyNote": "kept"})
    svc.chats.block(FINDER, chat_id, key())
    chat_doc = svc.client.collection("chats").document(chat_id).get().to_dict()
    assert chat_doc is not None
    assert (chat_doc["legacyNote"], chat_doc["status"], chat_doc["blockedBy"]) == (
        "kept",
        "blocked",
        FINDER.uid,
    )
