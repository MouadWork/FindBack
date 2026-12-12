"""Conflicting operations raced on the emulator (audit test gaps 13-16).

Both operations start together behind a barrier. Each behaves like a client: on
``TransactionContentionError`` it retries with the same idempotency key, and the test
fails if it makes no progress. Every test then checks that the stored data matches
what each caller was told, whichever operation won.
"""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from findback_backend.policies.decision import DenyReason
from findback_backend.repositories.chats import ChatRepository
from findback_backend.repositories.claims import ClaimRepository
from findback_backend.repositories.firestore_client import TransactionContentionError
from findback_backend.repositories.items import ItemRepository
from findback_backend.services.errors import ServiceError
from findback_contracts.chats import MessageCreateRequest
from findback_contracts.claims import ClaimCreateRequest, ClaimDecisionRequest
from findback_contracts.enums import ChatStatus, ClaimDecision, ClaimStatus, ItemStatus
from findback_contracts.items import ItemUpdateRequest
from tests.backend.integration._flows import (
    CLAIMANT,
    FINDER,
    accepted_chat,
    found_item,
    key,
    submit,
)
from tests.backend.integration.conftest import Services

pytestmark = [pytest.mark.integration, pytest.mark.parametrize("round_", range(3))]

OK = "ok"
MAX_ATTEMPTS = 10

type Outcome = tuple[str, Any]


def _until_resolved(operation: Callable[[], Any]) -> Outcome:
    """Retry contention like a client; return ("ok", result) or (deny reason, error)."""
    for _ in range(MAX_ATTEMPTS):
        try:
            return OK, operation()
        except TransactionContentionError:
            continue
        except ServiceError as error:
            return error.reason.value, error
    pytest.fail(f"no progress after {MAX_ATTEMPTS} attempts")


def _race(first: Callable[[], Any], second: Callable[[], Any]) -> tuple[Outcome, Outcome]:
    barrier = threading.Barrier(2)

    def run(operation: Callable[[], Any]) -> Outcome:
        barrier.wait(timeout=10)
        return _until_resolved(operation)

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(run, first)
        b = pool.submit(run, second)
        return a.result(timeout=120), b.result(timeout=120)


def test_accept_versus_reject(svc: Services, round_: int) -> None:
    """#13: exactly one decision wins; a chat exists only if the claim was accepted."""
    del round_
    claim_id = submit(svc, found_item(svc))
    accept_key, reject_key = key(), key()
    accept, reject = _race(
        lambda: svc.claims.decide(
            FINDER, claim_id, ClaimDecisionRequest(decision=ClaimDecision.ACCEPTED), accept_key
        ),
        lambda: svc.claims.decide(
            FINDER, claim_id, ClaimDecisionRequest(decision=ClaimDecision.REJECTED), reject_key
        ),
    )
    outcomes = sorted([accept[0], reject[0]])
    assert outcomes == sorted([OK, DenyReason.INVALID_STATE.value])
    stored = ClaimRepository(svc.client).get(claim_id)
    assert stored is not None
    chat = ChatRepository(svc.client).get(claim_id)
    if accept[0] == OK:
        assert stored.status is ClaimStatus.ACCEPTED
        assert chat is not None
    else:
        assert stored.status is ClaimStatus.REJECTED
        assert chat is None


def test_send_versus_block(svc: Services, round_: int) -> None:
    """#14: a message is stored only if the send was accepted; the chat ends blocked."""
    del round_
    _, chat_id = accepted_chat(svc)
    send_key, block_key = key(), key()
    send, block = _race(
        lambda: svc.chats.send(CLAIMANT, chat_id, MessageCreateRequest(text="hello"), send_key),
        lambda: svc.chats.block(FINDER, chat_id, block_key),
    )
    assert block[0] == OK
    assert send[0] in {OK, DenyReason.INVALID_STATE.value}
    chat = ChatRepository(svc.client).get(chat_id)
    assert chat is not None
    assert (chat.status, chat.blocked_by) == (ChatStatus.BLOCKED, FINDER.uid)
    stored = svc.chats.messages(FINDER, chat_id).messages
    if send[0] == OK:
        assert [m.id for m in stored] == [send[1].response.id]
    else:
        assert stored == []


def _edit(title: str) -> ItemUpdateRequest:
    return ItemUpdateRequest.model_validate(
        {
            "title": title,
            "category": "electronics",
            "color": "black",
            "description": "Found near the main science library steps.",
            "campusArea": "Science Library",
            "date": "2026-11-28",
            "questions": ["What sticker is inside the lid?"],
            "status": "active",
        }
    )


def test_item_edit_versus_mark_returned(svc: Services, round_: int) -> None:
    """#15: returned stays final; an accepted edit is never lost."""
    del round_
    item_id, chat_id = accepted_chat(svc)
    edit, returned = _race(
        lambda: svc.items.replace(FINDER, item_id, _edit("Edited while returning")),
        lambda: svc.chats.mark_returned(FINDER, chat_id, key()),
    )
    assert returned[0] == OK
    assert edit[0] in {OK, DenyReason.INVALID_STATE.value}
    item = ItemRepository(svc.client).get(item_id)
    chat = ChatRepository(svc.client).get(chat_id)
    assert item is not None
    assert chat is not None
    assert item.status is ItemStatus.RETURNED
    assert chat.status is ChatStatus.CLOSED
    if edit[0] == OK:  # the edit committed first, then the return marked it returned
        assert item.title == "Edited while returning"
    else:
        assert item.title == "Black Wireless Earbuds Case"


def test_item_delete_versus_claim_submission(svc: Services, round_: int) -> None:
    """#16: a claim exists only if it was accepted before the item disappeared."""
    del round_
    item_id = found_item(svc)
    request = ClaimCreateRequest(answers=["Green star sticker"])
    submit_key = key()
    deleted, claimed = _race(
        lambda: svc.items.delete(FINDER, item_id),
        lambda: svc.claims.submit(CLAIMANT, item_id, request, submit_key),
    )
    assert deleted[0] == OK
    assert claimed[0] in {OK, DenyReason.NOT_FOUND.value}
    assert ItemRepository(svc.client).get(item_id) is None
    claim = ClaimRepository(svc.client).get(f"{item_id}_{CLAIMANT.uid}")
    if claimed[0] == OK:
        assert claim is not None  # D4: the claim stays behind, as in the original
    else:
        assert claim is None
