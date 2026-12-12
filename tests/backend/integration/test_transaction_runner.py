"""``run_transaction`` on the real emulator: rollback, contention, create-only reruns."""

from typing import Any

import pytest
from google.api_core.exceptions import Aborted
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.policies.decision import DenyReason
from findback_backend.repositories.claims import ClaimRepository
from findback_backend.repositories.firestore_client import (
    TransactionContentionError,
    run_transaction,
)
from findback_backend.repositories.idempotency import IdempotencyRepository, RecordLookup
from findback_backend.services.errors import ServiceError
from findback_contracts.errors import ErrorCode
from findback_contracts.reports import ReportCreateRequest
from tests.backend.integration._flows import CLAIMANT, found_item, key, submit
from tests.backend.integration.conftest import ReadAfterWriteError, Services

pytestmark = pytest.mark.integration

REPORT = ReportCreateRequest.model_validate(
    {"targetType": "item", "targetId": "found1", "reason": "Contains personal student ID details"}
)


def _exists(svc: Services, collection: str, doc_id: str) -> bool:
    return bool(svc.client.collection(collection).document(doc_id).get().exists)


def test_read_time_abort_is_contention_and_writes_nothing(svc: Services) -> None:
    """Audit M2: an Aborted raised during the work (a read) after a buffered write."""
    calls = 0

    def work(tx: Transaction) -> None:
        nonlocal calls
        calls += 1
        tx.create(svc.client.collection("probe").document("p1"), {"n": 1})
        raise Aborted("Transaction lock timeout.")  # type: ignore[no-untyped-call]

    with pytest.raises(TransactionContentionError) as info:
        run_transaction(svc.client, work)
    assert isinstance(info.value.__cause__, Aborted)
    assert calls == 1  # the SDK does not retry read-time aborts
    assert not _exists(svc, "probe", "p1")


def test_any_failure_rolls_back_every_buffered_write(svc: Services) -> None:
    def work(tx: Transaction) -> None:
        tx.create(svc.client.collection("probe").document("a"), {"n": 1})
        tx.set(svc.client.collection("probe").document("b"), {"n": 2})
        raise ServiceError(DenyReason.FORBIDDEN, "probe.refused")

    with pytest.raises(ServiceError):
        run_transaction(svc.client, work)
    assert not _exists(svc, "probe", "a")
    assert not _exists(svc, "probe", "b")


def test_create_conflict_reruns_once_then_reports_claim_exists(
    svc: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#10: an unreadable stored claim reads as missing, so the create meets it at commit."""
    item_id = found_item(svc)
    claim_id = f"{item_id}_{CLAIMANT.uid}"
    svc.client.collection("claims").document(claim_id).set({"status": "unknown-state"})
    creates: list[str] = []
    original = ClaimRepository.create

    def counting(self: ClaimRepository, tx: Transaction, claim: Any) -> None:
        creates.append(claim.id)
        original(self, tx, claim)

    monkeypatch.setattr(ClaimRepository, "create", counting)
    with pytest.raises(ServiceError) as info:
        submit(svc, item_id)
    assert info.value.code is ErrorCode.CLAIM_EXISTS
    assert creates == [claim_id, claim_id]  # first attempt and exactly one rerun
    stored = svc.client.collection("claims").document(claim_id).get().to_dict()
    assert stored == {"status": "unknown-state"}  # untouched


def test_create_conflict_rerun_replays_the_committed_result(
    svc: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#10: a racer that missed the record at read time hits it at commit, then replays."""
    k = key()
    first = svc.reports.create(CLAIMANT, REPORT, k)
    original = IdempotencyRepository.get
    lookups: list[bool] = []

    def stale_once(self: IdempotencyRepository, tx: Transaction, record_id: str) -> RecordLookup:
        real = original(self, tx, record_id)
        lookups.append(real.exists)
        if len(lookups) == 1:
            return RecordLookup(exists=False, record=None)  # as if read before the commit
        return real

    monkeypatch.setattr(IdempotencyRepository, "get", stale_once)
    again = svc.reports.create(CLAIMANT, REPORT, k)
    assert lookups == [True, True]  # two runs: the commit conflict caused the rerun
    assert again.replayed
    assert again.response == first.response
    assert len(list(svc.client.collection("reports").stream())) == 1


def test_guard_catches_a_read_after_a_write(svc: Services) -> None:
    """#12: the autouse guard in conftest.py makes any read-after-write fail loudly."""

    def work(tx: Transaction) -> None:
        tx.set(svc.client.collection("probe").document("w"), {"n": 1})
        svc.client.collection("probe").document("r").get(transaction=tx)

    with pytest.raises(ReadAfterWriteError):
        run_transaction(svc.client, work)
    assert not _exists(svc, "probe", "w")
