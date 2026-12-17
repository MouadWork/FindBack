"""Idempotency (section 7.4) and reports against the emulator.

Replay returns the same body without a second write, a different body with the same
key is refused, parallel duplicates give exactly one write, refusals are not stored,
and records expire after 24 hours.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from findback_backend.policies.decision import DenyReason
from findback_backend.repositories.firestore_client import TransactionContentionError
from findback_backend.repositories.idempotency import COLLECTION as RECORDS
from findback_backend.repositories.items import ItemRepository
from findback_backend.repositories.mappers import report_from_doc
from findback_backend.services.errors import ServiceError
from findback_backend.services.idempotency import RECORD_TTL_MS, Idempotent, scope
from findback_contracts.chats import MessageCreateRequest, MessageView
from findback_contracts.claims import ClaimCreateRequest, ClaimDecisionRequest
from findback_contracts.common import CreatedResponse
from findback_contracts.enums import ClaimDecision
from findback_contracts.errors import ErrorCode
from findback_contracts.reports import ReportCreateRequest
from tests.backend.integration._flows import (
    CLAIMANT,
    FINDER,
    accepted_chat,
    found_item,
    item_request,
    key,
)
from tests.backend.integration.conftest import Services

pytestmark = pytest.mark.integration

REPORT = ReportCreateRequest.model_validate(
    {"targetType": "item", "targetId": "found1", "reason": "Contains personal student ID details"}
)


def _count(svc: Services, collection: str) -> int:
    return len(list(svc.client.collection(collection).stream()))


def test_replay_returns_same_response_without_second_write(svc: Services) -> None:
    k = key()
    first = svc.items.create(FINDER, item_request(), k)
    svc.clock.advance(1000)
    second = svc.items.create(FINDER, item_request(), k)
    assert (second.response, second.status_code, second.replayed) == (
        first.response,
        201,
        True,
    )
    assert _count(svc, "items") == 1
    assert _count(svc, RECORDS) == 1


def test_same_key_with_different_body_is_refused(svc: Services) -> None:
    k = key()
    svc.items.create(FINDER, item_request(), k)
    with pytest.raises(ServiceError) as info:
        svc.items.create(FINDER, item_request(title="Another title"), k)
    assert info.value.code is ErrorCode.IDEMPOTENCY_KEY_REUSED
    assert _count(svc, "items") == 1


def test_same_key_for_another_user_or_operation_does_not_collide(svc: Services) -> None:
    k = key()
    svc.items.create(FINDER, item_request(), k)
    svc.items.create(CLAIMANT, item_request(), k)
    svc.reports.create(FINDER, REPORT, k)
    assert _count(svc, "items") == 2
    assert _count(svc, "reports") == 1


def test_missing_key_is_refused_before_any_write(svc: Services) -> None:
    with pytest.raises(ServiceError) as info:
        svc.items.create(FINDER, item_request(), None)
    assert info.value.code is ErrorCode.IDEMPOTENCY_KEY_REQUIRED
    assert _count(svc, "items") == 0


def test_parallel_duplicates_write_exactly_once(svc: Services) -> None:
    """Racing duplicates never write twice; the key then resolves to one result.

    Under heavy contention (slow, traced test runs) the emulator may abort every racer
    until the SDK's retries run out: those requests fail with nothing written and are
    safe to retry with the same key.
    """
    k = key()

    def attempt(_: int) -> Idempotent[CreatedResponse] | None:
        try:
            return svc.items.create(FINDER, item_request(), k)
        except TransactionContentionError:
            return None

    with ThreadPoolExecutor(max_workers=5) as pool:
        done = [o for o in pool.map(attempt, range(5)) if o is not None]
    assert _count(svc, "items") <= 1
    assert sum(not r.replayed for r in done) <= 1
    final = svc.items.create(FINDER, item_request(), k)
    assert {r.response.id for r in done} <= {final.response.id}
    assert _count(svc, "items") == 1
    assert _count(svc, "itemSecrets") == 1
    assert _count(svc, RECORDS) == 1


def test_parallel_duplicate_messages_write_exactly_once(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    k = key()
    request = MessageCreateRequest(text="On my way")

    def attempt(_: int) -> Idempotent[MessageView] | None:
        try:
            return svc.chats.send(CLAIMANT, chat_id, request, k)
        except TransactionContentionError:
            return None

    with ThreadPoolExecutor(max_workers=5) as pool:
        done = [o for o in pool.map(attempt, range(5)) if o is not None]
    assert len(svc.chats.messages(FINDER, chat_id).messages) <= 1
    final = svc.chats.send(CLAIMANT, chat_id, request, k)
    assert {r.response.id for r in done} <= {final.response.id}
    assert [m.id for m in svc.chats.messages(FINDER, chat_id).messages] == [final.response.id]


def test_refusals_are_not_stored_so_the_key_can_be_retried(svc: Services) -> None:
    item_id = found_item(svc)
    k = key()
    with pytest.raises(ServiceError) as info:
        svc.claims.submit(CLAIMANT, item_id, ClaimCreateRequest(answers=[]), k)
    assert info.value.reason is DenyReason.INVALID_REQUEST
    fixed = ClaimCreateRequest(answers=["Green star sticker"])
    # Same key, corrected body: the refusal was not recorded, so this is a normal write.
    result = svc.claims.submit(CLAIMANT, item_id, fixed, k)
    assert not result.replayed
    assert result.response.id == f"{item_id}_{CLAIMANT.uid}"


def test_decision_replay_does_not_open_a_second_chat(svc: Services) -> None:
    item_id = found_item(svc)
    claim_id = svc.claims.submit(
        CLAIMANT, item_id, ClaimCreateRequest(answers=["Green star sticker"]), key()
    ).response.id
    k = key()
    accept = ClaimDecisionRequest(decision=ClaimDecision.ACCEPTED)
    first = svc.claims.decide(FINDER, claim_id, accept, k)
    again = svc.claims.decide(FINDER, claim_id, accept, k)
    assert again.replayed
    assert again.response == first.response
    assert _count(svc, "chats") == 1
    assert "expectedDetails" not in again.response.model_dump(by_alias=True)


def test_expired_record_is_ignored(svc: Services) -> None:
    k = key()
    first = svc.items.create(FINDER, item_request(), k)
    svc.clock.advance(RECORD_TTL_MS)
    second = svc.items.create(FINDER, item_request(), k)
    assert not second.replayed
    assert second.response.id != first.response.id
    assert _count(svc, "items") == 2
    assert _count(svc, RECORDS) == 1


def _only_record(svc: Services) -> tuple[str, dict[str, object]]:
    (snapshot,) = list(svc.client.collection(RECORDS).stream())
    data = snapshot.to_dict()
    assert data is not None
    return snapshot.id, data


def test_the_expiry_is_a_timestamp_a_ttl_policy_can_use(svc: Services) -> None:
    """Deployment D-8: Firestore TTL deletes only documents whose field is a timestamp."""
    svc.items.create(FINDER, item_request(), key())
    _, data = _only_record(svc)
    expires = data["expiresAt"]
    assert isinstance(expires, datetime)
    assert expires.tzinfo is not None
    created = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=int(str(data["createdAt"])))
    assert expires == created + timedelta(milliseconds=RECORD_TTL_MS)


def test_a_record_with_the_older_number_expiry_still_replays(svc: Services) -> None:
    k = key()
    first = svc.items.create(FINDER, item_request(), k)
    record_id, data = _only_record(svc)
    older = data | {"expiresAt": int(str(data["createdAt"])) + RECORD_TTL_MS}
    svc.client.collection(RECORDS).document(record_id).set(older)
    again = svc.items.create(FINDER, item_request(), k)
    assert again.replayed
    assert again.response == first.response
    assert _count(svc, "items") == 1


def test_report_is_stored_with_original_fields(svc: Services) -> None:
    k = key()
    created = svc.reports.create(CLAIMANT, REPORT, k)
    replay = svc.reports.create(CLAIMANT, REPORT, k)
    assert replay.replayed
    assert replay.response == created.response
    snapshot = svc.client.collection("reports").document(created.response.id).get()
    report = report_from_doc(snapshot.id, snapshot.to_dict())
    assert report is not None
    assert (report.reporter_uid, report.target_id, report.created_at) == (
        CLAIMANT.uid,
        "found1",
        svc.clock.now_ms(),
    )
    assert _count(svc, "reports") == 1


def test_items_list_is_capped_at_100_newest(svc: Services) -> None:
    for _ in range(101):
        svc.clock.advance(1)
        svc.items.create(FINDER, item_request(type="lost", expectedDetails=""), key())
    newest = ItemRepository(svc.client).newest()
    assert len(newest) == 100
    assert newest[0].created_at == svc.clock.now_ms()


@pytest.mark.parametrize(
    "damaged",
    [
        {"status": "pending"},
        {"uid": FINDER.uid, "status": "completed"},
        {"uid": 5, "operation": "reports.create", "status": "completed"},
    ],
    ids=["not-completed", "incomplete", "wrong-types"],
)
def test_damaged_record_does_not_block_the_key(svc: Services, damaged: dict[str, object]) -> None:
    """Audit L1: the damaged record is overwritten, and protection is restored after."""
    k = key()
    record_id = scope(FINDER, "reports.create", k, REPORT, {}).record_id
    svc.client.collection(RECORDS).document(record_id).set(damaged)
    first = svc.reports.create(FINDER, REPORT, k)
    assert not first.replayed
    again = svc.reports.create(FINDER, REPORT, k)
    assert again.replayed
    assert again.response == first.response
    other = ReportCreateRequest.model_validate(
        {"targetType": "chat", "targetId": "c1", "reason": "Asked for my password"}
    )
    with pytest.raises(ServiceError) as info:
        svc.reports.create(FINDER, other, k)
    assert info.value.code is ErrorCode.IDEMPOTENCY_KEY_REUSED
    assert _count(svc, "reports") == 1
