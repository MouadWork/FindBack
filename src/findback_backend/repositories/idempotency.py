"""``idempotencyRecords/{sha256}`` (new, server-only; architecture section 7.4).

``expiresAt`` is stored as a Firestore timestamp, because a TTL policy deletes only
documents whose TTL field is a timestamp (deployment D-8). Records written before
2026-12-17 hold it as epoch milliseconds; both forms are read.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from google.cloud import firestore
from google.cloud.firestore_v1.document import DocumentReference
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.repositories.firestore_client import is_valid_document_id

COLLECTION = "idempotencyRecords"
STATUS_COMPLETED = "completed"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MILLISECOND = timedelta(milliseconds=1)


def timestamp_of(epoch_ms: int) -> datetime:
    """Epoch milliseconds as an exact UTC datetime (no float rounding)."""
    return _EPOCH + epoch_ms * _MILLISECOND


def _with_epoch_expiry(data: dict[str, Any]) -> dict[str, Any]:
    """A timestamp ``expiresAt`` as epoch milliseconds; any other value is left to the checks."""
    value = data.get("expiresAt")
    if isinstance(value, datetime) and value.tzinfo is not None:
        return data | {"expiresAt": (value - _EPOCH) // _MILLISECOND}
    return data


@dataclass(frozen=True)
class IdempotencyRecord:
    """A completed request whose response can be replayed."""

    id: str
    uid: str
    operation: str
    request_hash: str
    response_status: int
    response_body: dict[str, Any]
    resource_id: str
    created_at: int
    expires_at: int


@dataclass(frozen=True)
class RecordLookup:
    """``exists`` without ``record`` means a damaged (unreadable or incomplete) record."""

    exists: bool
    record: IdempotencyRecord | None


def _record_from_doc(doc_id: str, data: dict[str, Any] | None) -> IdempotencyRecord | None:
    if data is None or data.get("status") != STATUS_COMPLETED:
        return None
    data = _with_epoch_expiry(data)
    try:
        record = IdempotencyRecord(
            id=doc_id,
            uid=data["uid"],
            operation=data["operation"],
            request_hash=data["requestHash"],
            response_status=data["responseStatus"],
            response_body=data["responseBody"],
            resource_id=data["resourceId"],
            created_at=data["createdAt"],
            expires_at=data["expiresAt"],
        )
    except KeyError:
        return None
    text_fields = (record.uid, record.operation, record.request_hash, record.resource_id)
    numbers = (record.response_status, record.created_at, record.expires_at)
    if not all(isinstance(v, str) for v in text_fields):
        return None
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in numbers):
        return None
    return record if isinstance(record.response_body, dict) else None


class IdempotencyRepository:
    def __init__(self, client: firestore.Client) -> None:
        self._client = client

    def _ref(self, record_id: str) -> DocumentReference:
        return self._client.collection(COLLECTION).document(record_id)

    def get(self, transaction: Transaction, record_id: str) -> RecordLookup:
        """The stored record; ``exists`` is true even when the document is unreadable."""
        if not is_valid_document_id(record_id):
            return RecordLookup(exists=False, record=None)
        snapshot = self._ref(record_id).get(transaction=transaction)
        if not snapshot.exists:
            return RecordLookup(exists=False, record=None)
        return RecordLookup(exists=True, record=_record_from_doc(snapshot.id, snapshot.to_dict()))

    def save(self, transaction: Transaction, record: IdempotencyRecord, *, replace: bool) -> None:
        """Create the record, or overwrite an expired or damaged one when ``replace`` is true."""
        doc = {
            "uid": record.uid,
            "operation": record.operation,
            "requestHash": record.request_hash,
            "status": STATUS_COMPLETED,
            "responseStatus": record.response_status,
            "responseBody": record.response_body,
            "resourceId": record.resource_id,
            "createdAt": record.created_at,
            "expiresAt": timestamp_of(record.expires_at),
        }
        ref = self._ref(record.id)
        if replace:
            transaction.set(ref, doc)
        else:
            transaction.create(ref, doc)
