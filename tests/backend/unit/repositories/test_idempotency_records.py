"""Stored idempotency records are read defensively."""

from typing import Any

import pytest

from findback_backend.repositories.idempotency import IdempotencyRecord, _record_from_doc

GOOD: dict[str, Any] = {
    "uid": "user_claimant",
    "operation": "reports.create",
    "requestHash": "ab" * 32,
    "status": "completed",
    "responseStatus": 201,
    "responseBody": {"id": "r1"},
    "resourceId": "r1",
    "createdAt": 1,
    "expiresAt": 2,
}


def test_complete_record_is_read() -> None:
    assert _record_from_doc("k", GOOD) == IdempotencyRecord(
        id="k",
        uid="user_claimant",
        operation="reports.create",
        request_hash="ab" * 32,
        response_status=201,
        response_body={"id": "r1"},
        resource_id="r1",
        created_at=1,
        expires_at=2,
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("status", "pending"),
        ("uid", None),
        ("uid", 5),
        ("responseStatus", "201"),
        ("responseStatus", True),
        ("expiresAt", 2.5),
        ("responseBody", ["r1"]),
    ],
)
def test_damaged_record_reads_as_missing(field: str, value: Any) -> None:
    doc = dict(GOOD)
    if value is None:
        doc.pop(field)
    else:
        doc[field] = value
    assert _record_from_doc("k", doc) is None


def test_missing_document_reads_as_missing() -> None:
    assert _record_from_doc("k", None) is None
