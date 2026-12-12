"""``IdempotencyService.begin`` decisions, including damaged records (audit L1)."""

from dataclasses import replace
from typing import Any

import pytest

from findback_backend.domain.actor import Actor
from findback_backend.repositories.idempotency import IdempotencyRecord, RecordLookup
from findback_backend.services.errors import ServiceError
from findback_backend.services.idempotency import (
    RECORD_TTL_MS,
    IdempotencyService,
    Idempotent,
    Pending,
    scope,
)
from findback_contracts.common import CreatedResponse
from findback_contracts.errors import ErrorCode
from findback_contracts.reports import ReportCreateRequest

NOW = 1_764_370_000_000
ACTOR = Actor.create("user_a", "Alice")
BODY = ReportCreateRequest.model_validate(
    {"targetType": "item", "targetId": "found1", "reason": "Spam listing"}
)
SCOPE = scope(ACTOR, "reports.create", "0b6f3c1e-8f7a-4d2b-9c51-3e2a7d9b1f00", BODY, {})
STORED = IdempotencyRecord(
    id=SCOPE.record_id,
    uid=SCOPE.uid,
    operation=SCOPE.operation,
    request_hash=SCOPE.request_hash,
    response_status=201,
    response_body={"id": "r1"},
    resource_id="r1",
    created_at=NOW,
    expires_at=NOW + RECORD_TTL_MS,
)


class _Records:
    def __init__(self, lookup: RecordLookup) -> None:
        self.lookup = lookup
        self.saved: list[tuple[IdempotencyRecord, bool]] = []

    def get(self, transaction: Any, record_id: str) -> RecordLookup:
        del transaction
        assert record_id == SCOPE.record_id
        return self.lookup

    def save(self, transaction: Any, record: IdempotencyRecord, *, replace: bool) -> None:
        del transaction
        self.saved.append((record, replace))


def _begin(lookup: RecordLookup, now: int = NOW) -> Idempotent[CreatedResponse] | Pending:
    service = IdempotencyService(_Records(lookup))  # type: ignore[arg-type]
    return service.begin(object(), SCOPE, now, CreatedResponse)  # type: ignore[arg-type]


def test_missing_record_creates() -> None:
    assert _begin(RecordLookup(exists=False, record=None)) == Pending(SCOPE, overwrite=False)


def test_damaged_record_is_overwritten_not_blocking() -> None:
    assert _begin(RecordLookup(exists=True, record=None)) == Pending(SCOPE, overwrite=True)


def test_expired_record_is_overwritten() -> None:
    lookup = RecordLookup(exists=True, record=STORED)
    assert _begin(lookup, now=NOW + RECORD_TTL_MS) == Pending(SCOPE, overwrite=True)


def test_matching_record_replays() -> None:
    result = _begin(RecordLookup(exists=True, record=STORED), now=NOW + 1)
    assert result == Idempotent(CreatedResponse(id="r1"), 201, replayed=True)


@pytest.mark.parametrize("field", ["request_hash", "uid", "operation"])
def test_different_request_is_refused(field: str) -> None:
    changes: dict[str, Any] = {field: "different"}
    changed = replace(STORED, **changes)
    with pytest.raises(ServiceError) as info:
        _begin(RecordLookup(exists=True, record=changed), now=NOW + 1)
    assert info.value.code is ErrorCode.IDEMPOTENCY_KEY_REUSED


def test_finish_overwrites_only_when_begin_said_so() -> None:
    for overwrite in (False, True):
        records = _Records(RecordLookup(exists=False, record=None))
        service = IdempotencyService(records)  # type: ignore[arg-type]
        result = Idempotent(CreatedResponse(id="r1"), 201)
        pending = Pending(SCOPE, overwrite=overwrite)
        service.finish(object(), pending, NOW, result, "r1")  # type: ignore[arg-type]
        ((saved, replaced),) = records.saved
        assert replaced is overwrite
        assert (saved.response_body, saved.expires_at) == ({"id": "r1"}, NOW + RECORD_TTL_MS)
