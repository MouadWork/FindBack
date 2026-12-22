"""Idempotency (architecture section 7.4).

``scope`` is computed before the transaction (key check, record ID, request
fingerprint). Inside the transaction, ``begin`` is the first read: it either returns
the stored response to replay, refuses a reused key, or lets the business write go
ahead. ``finish`` then writes the record in the same transaction, so exactly one
business write can ever happen per key.

Only successful results are stored; any refusal raises before ``finish``, so the
client can correct the request and retry with the same key.
"""

import re
from dataclasses import dataclass
from typing import Any

from google.cloud.firestore_v1.transaction import Transaction
from pydantic import BaseModel

from findback_backend.domain.actor import Actor
from findback_backend.policies.decision import DenyReason
from findback_backend.repositories.idempotency import IdempotencyRecord, IdempotencyRepository
from findback_backend.security.hashing import canonical_json, sha256_hex
from findback_backend.services.errors import ServiceError
from findback_contracts.errors import ErrorCode
from findback_contracts.limits import IDEMPOTENCY_KEY_MAX, IDEMPOTENCY_KEY_MIN

RECORD_TTL_MS = 24 * 60 * 60 * 1000

# Printable ASCII without spaces: covers UUIDs and other client-generated tokens.
_KEY = re.compile(rf"[\x21-\x7e]{{{IDEMPOTENCY_KEY_MIN},{IDEMPOTENCY_KEY_MAX}}}")


@dataclass(frozen=True)
class IdempotencyScope:
    uid: str
    operation: str
    record_id: str
    request_hash: str


@dataclass(frozen=True)
class Idempotent[R: BaseModel]:
    """A service result. ``replayed`` is true when it came from a stored record."""

    response: R
    status_code: int
    replayed: bool = False


@dataclass(frozen=True)
class Pending:
    """Returned by ``begin`` when the business write should run."""

    scope: IdempotencyScope
    overwrite: bool


def scope(
    actor: Actor, operation: str, key: str | None, body: BaseModel | None, path: dict[str, str]
) -> IdempotencyScope:
    """``operation`` is a fixed name such as ``claims.create``; ``path`` holds path parameters."""
    if key is None or not _KEY.fullmatch(key):
        raise ServiceError(
            DenyReason.INVALID_REQUEST,
            "idempotency.key_required",
            ErrorCode.IDEMPOTENCY_KEY_REQUIRED,
        )
    path_part = "".join(f":{name}={path[name]}" for name in sorted(path))
    full_operation = operation + path_part
    fingerprint: dict[str, Any] = {
        "body": None if body is None else body.model_dump(mode="json"),
        "path": path,
    }
    return IdempotencyScope(
        uid=actor.uid,
        operation=full_operation,
        record_id=sha256_hex(f"{actor.uid}\n{full_operation}\n{key}"),
        request_hash=sha256_hex(canonical_json(fingerprint)),
    )


class IdempotencyService:
    def __init__(self, records: IdempotencyRepository) -> None:
        self._records = records

    def begin[R: BaseModel](
        self, transaction: Transaction, scope_: IdempotencyScope, now: int, model: type[R]
    ) -> Idempotent[R] | Pending:
        """First read of the transaction: a stored response to replay, or ``Pending``."""
        lookup = self._records.get(transaction, scope_.record_id)
        record = lookup.record
        if not lookup.exists:
            return Pending(scope_, overwrite=False)
        if record is None:
            # Damaged record (never written by this code): it proves nothing about the
            # earlier request, so it is overwritten instead of blocking the key forever.
            return Pending(scope_, overwrite=True)
        if record.expires_at <= now:
            return Pending(scope_, overwrite=True)
        if (record.uid, record.operation, record.request_hash) != (
            scope_.uid,
            scope_.operation,
            scope_.request_hash,
        ):
            raise ServiceError(
                DenyReason.INVALID_REQUEST,
                "idempotency.key_reused",
                ErrorCode.IDEMPOTENCY_KEY_REUSED,
            )
        response = model.model_validate(record.response_body)
        return Idempotent(response, record.response_status, replayed=True)

    def finish[R: BaseModel](
        self,
        transaction: Transaction,
        pending: Pending,
        now: int,
        result: Idempotent[R],
        resource_id: str,
    ) -> Idempotent[R]:
        """Store the successful result in the same transaction as the business write."""
        self._records.save(
            transaction,
            IdempotencyRecord(
                id=pending.scope.record_id,
                uid=pending.scope.uid,
                operation=pending.scope.operation,
                request_hash=pending.scope.request_hash,
                response_status=result.status_code,
                response_body=result.response.model_dump(mode="json", by_alias=True),
                resource_id=resource_id,
                created_at=now,
                expires_at=now + RECORD_TTL_MS,
            ),
            replace=pending.overwrite,
        )
        return result
