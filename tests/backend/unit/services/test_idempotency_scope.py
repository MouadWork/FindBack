"""Idempotency key checks, record IDs and request fingerprints (section 7.4)."""

import pytest

from findback_backend.domain.actor import Actor
from findback_backend.policies.decision import ALLOW, Deny, DenyReason
from findback_backend.services.errors import ServiceError, check
from findback_backend.services.idempotency import scope
from findback_contracts.claims import ClaimCreateRequest
from findback_contracts.errors import ErrorCode
from findback_contracts.limits import IDEMPOTENCY_KEY_MAX, IDEMPOTENCY_KEY_MIN
from findback_contracts.reports import ReportCreateRequest

ALICE = Actor.create("user_a", "Alice")
BOB = Actor.create("user_b", "Bob")
KEY = "0b6f3c1e-8f7a-4d2b-9c51-3e2a7d9b1f00"
BODY = ClaimCreateRequest(answers=["Green star sticker"])


@pytest.mark.parametrize(
    "key",
    [
        None,
        "",
        "a" * (IDEMPOTENCY_KEY_MIN - 1),
        "a" * (IDEMPOTENCY_KEY_MAX + 1),
        "has a space in it ok",
        "tab\tseparated-key-value",
        "caf" + chr(0xE9) + "-0123456789abc",
    ],
)
def test_missing_or_invalid_key_is_refused(key: str | None) -> None:
    with pytest.raises(ServiceError) as info:
        scope(ALICE, "claims.create", key, BODY, {"itemId": "found1"})
    assert info.value.reason is DenyReason.INVALID_REQUEST
    assert info.value.code is ErrorCode.IDEMPOTENCY_KEY_REQUIRED


@pytest.mark.parametrize("length", [IDEMPOTENCY_KEY_MIN, IDEMPOTENCY_KEY_MAX])
def test_key_length_bounds_are_accepted(length: int) -> None:
    scope(ALICE, "claims.create", "k" * length, BODY, {"itemId": "found1"})


def test_same_request_gives_same_scope() -> None:
    a = scope(ALICE, "claims.create", KEY, BODY, {"itemId": "found1"})
    b = scope(
        ALICE,
        "claims.create",
        KEY,
        ClaimCreateRequest(answers=["Green star sticker"]),
        {"itemId": "found1"},
    )
    assert a == b
    assert a.operation == "claims.create:itemId=found1"
    assert len(a.record_id) == len(a.request_hash) == 64


def test_record_id_differs_by_user_operation_path_and_key() -> None:
    base = scope(ALICE, "claims.create", KEY, BODY, {"itemId": "found1"})
    others = [
        scope(BOB, "claims.create", KEY, BODY, {"itemId": "found1"}),
        scope(ALICE, "claims.decide", KEY, BODY, {"itemId": "found1"}),
        scope(ALICE, "claims.create", KEY, BODY, {"itemId": "found2"}),
        scope(ALICE, "claims.create", KEY[::-1], BODY, {"itemId": "found1"}),
    ]
    assert all(o.record_id != base.record_id for o in others)


def test_fingerprint_follows_the_validated_body() -> None:
    base = scope(ALICE, "claims.create", KEY, BODY, {"itemId": "found1"})
    changed = scope(
        ALICE,
        "claims.create",
        KEY,
        ClaimCreateRequest(answers=["Red sticker"]),
        {"itemId": "found1"},
    )
    assert changed.record_id == base.record_id
    assert changed.request_hash != base.request_hash
    # Trimming happens during validation, so surrounding spaces don't change the fingerprint.
    trimmed = scope(
        ALICE,
        "claims.create",
        KEY,
        ClaimCreateRequest(answers=["  Green star sticker  "]),
        {"itemId": "found1"},
    )
    assert trimmed.request_hash == base.request_hash


def test_bodyless_operations_have_a_fingerprint() -> None:
    a = scope(ALICE, "chats.block", KEY, None, {"chatId": "c1"})
    b = scope(ALICE, "chats.block", KEY, None, {"chatId": "c1"})
    assert a == b
    report = ReportCreateRequest.model_validate(
        {"targetType": "item", "targetId": "found1", "reason": "Spam listing"}
    )
    assert scope(ALICE, "reports.create", KEY, report, {}).operation == "reports.create"


def test_service_error_from_deny_maps_claim_exists() -> None:
    error = ServiceError.from_deny(Deny(DenyReason.CLAIM_EXISTS, "claims.create.create_only"))
    assert error.code is ErrorCode.CLAIM_EXISTS
    assert error.rule == "claims.create.create_only"
    other = ServiceError.from_deny(Deny(DenyReason.FORBIDDEN, "items.update.owner"))
    assert other.code is None


def test_check_raises_only_on_deny() -> None:
    check(ALLOW)
    with pytest.raises(ServiceError) as info:
        check(Deny(DenyReason.NOT_FOUND, "claims.read.member"))
    assert info.value.reason is DenyReason.NOT_FOUND
