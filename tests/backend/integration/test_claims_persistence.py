"""Claim service against the emulator: submit, list, view, decide (with the chat)."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from findback_backend.domain.actor import Actor
from findback_backend.policies.decision import DenyReason
from findback_backend.repositories.chats import ChatRepository
from findback_backend.repositories.claims import ClaimRepository
from findback_backend.repositories.firestore_client import TransactionContentionError
from findback_backend.services.errors import ServiceError
from findback_contracts.claims import ClaimCreateRequest, ClaimDecisionRequest
from findback_contracts.enums import ChatStatus, ClaimDecision, ClaimStatus
from findback_contracts.errors import ErrorCode
from tests.backend.integration._flows import (
    ATTACKER,
    CLAIMANT,
    FINDER,
    found_item,
    key,
    submit,
)
from tests.backend.integration.conftest import Services

pytestmark = pytest.mark.integration

ACCEPT = ClaimDecisionRequest(decision=ClaimDecision.ACCEPTED)
REJECT = ClaimDecisionRequest(decision=ClaimDecision.REJECTED)


def test_submit_creates_pending_claim(svc: Services) -> None:
    item_id = found_item(svc, title="T" * 120)
    claim_id = submit(svc, item_id)
    assert claim_id == f"{item_id}_{CLAIMANT.uid}"
    claim = ClaimRepository(svc.client).get(claim_id)
    assert claim is not None
    assert (claim.status, claim.finder_uid, claim.claimant_name) == (
        ClaimStatus.PENDING,
        FINDER.uid,
        "Mouad",
    )
    assert claim.item_title == "T" * 120


def test_second_claim_by_same_user_is_claim_exists(svc: Services) -> None:
    item_id = found_item(svc)
    submit(svc, item_id)
    with pytest.raises(ServiceError) as info:
        submit(svc, item_id)
    assert info.value.reason is DenyReason.CLAIM_EXISTS
    assert info.value.code is ErrorCode.CLAIM_EXISTS


@pytest.mark.parametrize(
    ("claimant", "item_changes", "answers", "reason"),
    [
        (FINDER, {}, 1, DenyReason.FORBIDDEN),  # no self-claim
        (CLAIMANT, {"type": "lost"}, 1, DenyReason.INVALID_STATE),  # found items only
        (CLAIMANT, {}, 0, DenyReason.INVALID_REQUEST),  # answers = questions (D5)
        (CLAIMANT, {}, 2, DenyReason.INVALID_REQUEST),
    ],
)
def test_submit_refusals(
    svc: Services,
    claimant: Actor,
    item_changes: dict[str, Any],
    answers: int,
    reason: DenyReason,
) -> None:
    item_id = found_item(svc, **item_changes)
    with pytest.raises(ServiceError) as info:
        submit(svc, item_id, claimant=claimant, answers=answers)
    assert info.value.reason is reason
    assert ClaimRepository(svc.client).by_finder(FINDER.uid) == []


def test_submit_on_missing_or_returned_item(svc: Services) -> None:
    with pytest.raises(ServiceError) as info:
        submit(svc, "missing")
    assert info.value.reason is DenyReason.NOT_FOUND
    item_id = found_item(svc)
    svc.client.collection("items").document(item_id).update({"status": "returned"})
    with pytest.raises(ServiceError) as info:
        submit(svc, item_id)
    assert info.value.reason is DenyReason.INVALID_STATE


def test_parallel_claims_by_same_user_create_exactly_one(svc: Services) -> None:
    item_id = found_item(svc)
    request = ClaimCreateRequest(answers=["Green star sticker"])

    def attempt(_: int) -> str:
        try:
            return svc.claims.submit(CLAIMANT, item_id, request, key()).response.id
        except ServiceError as error:
            return error.reason.value
        except TransactionContentionError:
            return "contention"  # nothing written, safe to retry

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(attempt, range(4)))
    claim_id = f"{item_id}_{CLAIMANT.uid}"
    assert outcomes.count(claim_id) <= 1
    assert set(outcomes) <= {claim_id, DenyReason.CLAIM_EXISTS.value, "contention"}
    if claim_id not in outcomes:  # every racer hit contention: a retry creates it once
        assert attempt(0) in {claim_id, DenyReason.CLAIM_EXISTS.value}
    assert len(ClaimRepository(svc.client).by_finder(FINDER.uid)) == 1


def test_lists_by_role_and_finder_sees_notes(svc: Services) -> None:
    item_id = found_item(svc)
    claim_id = submit(svc, item_id)
    finder_view = svc.claims.list_as_finder(FINDER).claims
    assert [(c.id, c.expected_details) for c in finder_view] == [
        (claim_id, "Has a green star sticker inside.")
    ]
    claimant_view = svc.claims.list_as_claimant(CLAIMANT).claims
    assert [c.id for c in claimant_view] == [claim_id]
    assert "expectedDetails" not in claimant_view[0].model_dump(by_alias=True)
    assert svc.claims.list_as_finder(CLAIMANT).claims == []
    assert svc.claims.list_as_claimant(ATTACKER).claims == []


def test_view_is_members_only(svc: Services) -> None:
    claim_id = submit(svc, found_item(svc))
    assert svc.claims.get(FINDER, claim_id).id == claim_id
    assert svc.claims.get(CLAIMANT, claim_id).id == claim_id
    for actor, claim in ((ATTACKER, claim_id), (FINDER, "missing")):
        with pytest.raises(ServiceError) as info:
            svc.claims.get(actor, claim)
        assert info.value.reason is DenyReason.NOT_FOUND


def test_accept_opens_chat_in_same_transaction(svc: Services) -> None:
    claim_id = submit(svc, found_item(svc))
    svc.clock.advance(1000)
    result = svc.claims.decide(FINDER, claim_id, ACCEPT, key())
    assert result.response.status is ClaimStatus.ACCEPTED
    chat = ChatRepository(svc.client).get(claim_id)
    assert chat is not None
    assert chat.status is ChatStatus.OPEN
    assert set(chat.participants) == {FINDER.uid, CLAIMANT.uid}
    assert chat.created_at == svc.clock.now_ms()


def test_reject_opens_no_chat(svc: Services) -> None:
    claim_id = submit(svc, found_item(svc))
    svc.claims.decide(FINDER, claim_id, REJECT, key())
    assert ChatRepository(svc.client).get(claim_id) is None
    stored = ClaimRepository(svc.client).get(claim_id)
    assert stored is not None
    assert stored.status is ClaimStatus.REJECTED


@pytest.mark.parametrize(
    ("actor", "reason"),
    [(CLAIMANT, DenyReason.FORBIDDEN), (ATTACKER, DenyReason.NOT_FOUND)],
)
def test_only_finder_decides(svc: Services, actor: Actor, reason: DenyReason) -> None:
    claim_id = submit(svc, found_item(svc))
    with pytest.raises(ServiceError) as info:
        svc.claims.decide(actor, claim_id, ACCEPT, key())
    assert info.value.reason is reason
    assert ChatRepository(svc.client).get(claim_id) is None


def test_decided_claim_is_final(svc: Services) -> None:
    claim_id = submit(svc, found_item(svc))
    svc.claims.decide(FINDER, claim_id, REJECT, key())
    with pytest.raises(ServiceError) as info:
        svc.claims.decide(FINDER, claim_id, ACCEPT, key())
    assert info.value.reason is DenyReason.INVALID_STATE
    assert ChatRepository(svc.client).get(claim_id) is None


def test_decide_missing_claim_is_not_found(svc: Services) -> None:
    with pytest.raises(ServiceError) as info:
        svc.claims.decide(FINDER, "missing_claim", ACCEPT, key())
    assert info.value.reason is DenyReason.NOT_FOUND


def test_submit_replay_returns_same_claim(svc: Services) -> None:
    """#1."""
    item_id = found_item(svc)
    k = key()
    request = ClaimCreateRequest(answers=["Green star sticker"])
    first = svc.claims.submit(CLAIMANT, item_id, request, k)
    svc.clock.advance(1000)
    again = svc.claims.submit(CLAIMANT, item_id, request, k)
    assert again.replayed
    assert (again.response, again.status_code) == (first.response, 201)
    claims = ClaimRepository(svc.client).by_finder(FINDER.uid)
    assert len(claims) == 1
    assert claims[0].created_at == claims[0].updated_at == svc.clock.now_ms() - 1000


def test_decision_keeps_unknown_and_legacy_fields(svc: Services) -> None:
    """Audit L2: a decision updates only status and updatedAt, like decideClaim."""
    claim_id = submit(svc, found_item(svc))
    ref = svc.client.collection("claims").document(claim_id)
    ref.update({"legacyNote": "kept"})
    svc.claims.decide(FINDER, claim_id, REJECT, key())
    doc = ref.get().to_dict()
    assert doc is not None
    assert (doc["legacyNote"], doc["status"]) == ("kept", "rejected")
    assert doc["answers"] == ["Green star sticker"]


def test_finder_list_shows_notes_for_every_claim_on_the_same_item(svc: Services) -> None:
    item_id = found_item(svc)
    first = submit(svc, item_id)
    svc.clock.advance(1000)
    second = submit(svc, item_id, claimant=ATTACKER)
    views = svc.claims.list_as_finder(FINDER).claims
    assert [v.id for v in views] == [second, first]
    assert {v.expected_details for v in views} == {"Has a green star sticker inside."}
