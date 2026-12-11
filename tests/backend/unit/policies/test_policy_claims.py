"""Allow/deny table for claim policies (original ``match /claims/{claimId}``).

Includes the found-only, no-self-claim, forged-finder and terminal-state cases.
"""

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest

from findback_backend.domain.actor import Actor
from findback_backend.policies.claims import (
    can_create_claim,
    can_decide_claim,
    can_delete_claim,
    can_list_claims,
    can_view_claim,
)
from findback_backend.policies.decision import ALLOW, Decision, Deny, DenyReason
from findback_contracts.enums import ClaimStatus, ItemStatus
from tests.backend.unit.policies._samples import (
    ANONYMOUS,
    ATTACKER,
    ATTACKER_UID,
    CLAIMANT,
    CLAIMANT_UID,
    FINDER,
    FINDER_UID,
    NOW,
    claim,
    found_item,
    lost_item,
)

ITEM = found_item()
LOST = lost_item()
CLAIM = claim(ITEM)
ACCEPTED = replace(CLAIM, status=ClaimStatus.ACCEPTED, updated_at=NOW + 3000)
REJECTED = replace(CLAIM, status=ClaimStatus.REJECTED, updated_at=NOW + 3000)
U = DenyReason

CASES: list[tuple[str, Callable[[], Decision], Decision]] = [
    # create
    ("create_valid", lambda: can_create_claim(CLAIMANT, ITEM, CLAIM, None), ALLOW),
    (
        "create_item_without_questions",
        lambda: can_create_claim(
            CLAIMANT, replace(ITEM, questions=()), replace(CLAIM, answers=()), None
        ),
        ALLOW,
    ),
    (
        "create_signed_out",
        lambda: can_create_claim(ANONYMOUS, ITEM, CLAIM, None),
        Deny(U.UNAUTHENTICATED, "claims.create.signed_in"),
    ),
    (
        "create_missing_item",
        lambda: can_create_claim(CLAIMANT, None, CLAIM, None),
        Deny(U.NOT_FOUND, "claims.create.item_exists"),
    ),
    (
        "create_for_other_item",
        lambda: can_create_claim(CLAIMANT, ITEM, replace(CLAIM, item_id="found2"), None),
        Deny(U.INVALID_REQUEST, "claims.create.item_id_matches"),
    ),
    (
        "create_in_someone_elses_name",
        lambda: can_create_claim(ATTACKER, ITEM, CLAIM, None),
        Deny(U.FORBIDDEN, "claims.create.claimant_is_caller"),
    ),
    (
        "create_on_item_with_empty_id",
        lambda: can_create_claim(CLAIMANT, replace(ITEM, id=""), replace(CLAIM, item_id=""), None),
        Deny(U.INVALID_REQUEST, "claims.create.valid_ids"),
    ),
    (
        "create_with_wrong_id",
        lambda: can_create_claim(CLAIMANT, ITEM, replace(CLAIM, id="custom-id"), None),
        Deny(U.INVALID_REQUEST, "claims.create.id_format"),
    ),
    (
        "create_on_lost_item",
        lambda: can_create_claim(FINDER, LOST, claim(LOST, claimant_uid=FINDER_UID), None),
        Deny(U.INVALID_STATE, "claims.create.found_only"),
    ),
    (
        "create_on_returned_item",
        lambda: can_create_claim(CLAIMANT, replace(ITEM, status=ItemStatus.RETURNED), CLAIM, None),
        Deny(U.INVALID_STATE, "claims.create.item_active"),
    ),
    (
        "create_self_claim_by_finder",
        lambda: can_create_claim(FINDER, ITEM, claim(ITEM, claimant_uid=FINDER_UID), None),
        Deny(U.FORBIDDEN, "claims.create.no_self_claim"),
    ),
    (
        "create_naming_self_as_finder",
        lambda: can_create_claim(CLAIMANT, ITEM, replace(CLAIM, finder_uid=CLAIMANT_UID), None),
        Deny(U.FORBIDDEN, "claims.create.no_self_claim"),
    ),
    (
        "create_forged_finder",
        lambda: can_create_claim(CLAIMANT, ITEM, replace(CLAIM, finder_uid=ATTACKER_UID), None),
        Deny(U.FORBIDDEN, "claims.create.finder_is_owner"),
    ),
    (
        "create_pre_accepted",
        lambda: can_create_claim(CLAIMANT, ITEM, ACCEPTED, None),
        Deny(U.INVALID_REQUEST, "claims.create.status_pending"),
    ),
    (
        "create_too_few_answers",
        lambda: can_create_claim(CLAIMANT, ITEM, replace(CLAIM, answers=()), None),
        Deny(U.INVALID_REQUEST, "claims.create.answers_match_questions"),
    ),
    (
        "create_too_many_answers",
        lambda: can_create_claim(CLAIMANT, ITEM, replace(CLAIM, answers=("a", "b")), None),
        Deny(U.INVALID_REQUEST, "claims.create.answers_match_questions"),
    ),
    (
        "create_twice",
        lambda: can_create_claim(CLAIMANT, ITEM, CLAIM, CLAIM),
        Deny(U.CLAIM_EXISTS, "claims.create.create_only"),
    ),
    # list and read
    ("list_signed_in", lambda: can_list_claims(CLAIMANT), ALLOW),
    (
        "list_signed_out",
        lambda: can_list_claims(ANONYMOUS),
        Deny(U.UNAUTHENTICATED, "claims.list.signed_in"),
    ),
    ("read_claimant", lambda: can_view_claim(CLAIMANT, CLAIM), ALLOW),
    ("read_finder", lambda: can_view_claim(FINDER, CLAIM), ALLOW),
    (
        "read_signed_out",
        lambda: can_view_claim(ANONYMOUS, CLAIM),
        Deny(U.UNAUTHENTICATED, "claims.read.signed_in"),
    ),
    (
        "read_attacker",
        lambda: can_view_claim(ATTACKER, CLAIM),
        Deny(U.NOT_FOUND, "claims.read.member"),
    ),
    ("read_missing", lambda: can_view_claim(FINDER, None), Deny(U.NOT_FOUND, "claims.read.member")),
    # decide
    ("decide_accept", lambda: can_decide_claim(FINDER, CLAIM, ACCEPTED), ALLOW),
    ("decide_reject", lambda: can_decide_claim(FINDER, CLAIM, REJECTED), ALLOW),
    (
        "decide_signed_out",
        lambda: can_decide_claim(ANONYMOUS, CLAIM, ACCEPTED),
        Deny(U.UNAUTHENTICATED, "claims.decide.signed_in"),
    ),
    (
        "decide_missing",
        lambda: can_decide_claim(FINDER, None, ACCEPTED),
        Deny(U.NOT_FOUND, "claims.decide.member"),
    ),
    (
        "decide_attacker",
        lambda: can_decide_claim(ATTACKER, CLAIM, ACCEPTED),
        Deny(U.NOT_FOUND, "claims.decide.member"),
    ),
    (
        "decide_own_claim_as_claimant",
        lambda: can_decide_claim(CLAIMANT, CLAIM, ACCEPTED),
        Deny(U.FORBIDDEN, "claims.decide.finder_only"),
    ),
    (
        "decide_already_accepted",
        lambda: can_decide_claim(FINDER, ACCEPTED, REJECTED),
        Deny(U.INVALID_STATE, "claims.decide.pending_only"),
    ),
    (
        "decide_already_rejected",
        lambda: can_decide_claim(FINDER, REJECTED, ACCEPTED),
        Deny(U.INVALID_STATE, "claims.decide.pending_only"),
    ),
    (
        "decide_back_to_pending",
        lambda: can_decide_claim(FINDER, CLAIM, CLAIM),
        Deny(U.INVALID_REQUEST, "claims.decide.decision_value"),
    ),
    # delete
    (
        "delete_finder",
        lambda: can_delete_claim(FINDER, CLAIM),
        Deny(U.FORBIDDEN, "claims.delete.never"),
    ),
    (
        "delete_claimant",
        lambda: can_delete_claim(CLAIMANT, CLAIM),
        Deny(U.FORBIDDEN, "claims.delete.never"),
    ),
]


@pytest.mark.parametrize(("check", "expected"), [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_claim_policy(check: Callable[[], Decision], expected: Decision) -> None:
    assert check() == expected


@pytest.mark.parametrize(
    "change",
    [
        {"id": "other_id"},
        {"item_id": "found2"},
        {"item_title": "Changed"},
        {"claimant_uid": ATTACKER_UID},
        {"claimant_name": "Changed"},
        {"finder_uid": ATTACKER_UID},
        {"answers": ("Changed answer",)},
        {"created_at": NOW + 5},
    ],
    ids=lambda change: next(iter(change)),
)
def test_a_decision_changes_only_status_and_update_time(change: dict[str, Any]) -> None:
    proposed = replace(ACCEPTED, **change)
    assert can_decide_claim(FINDER, CLAIM, proposed) == Deny(
        U.FORBIDDEN, "claims.decide.immutable_fields"
    )


@pytest.mark.parametrize(
    ("item_id", "claimant_uid"),
    [("", CLAIMANT_UID), ("found/1", CLAIMANT_UID), ("/", CLAIMANT_UID), ("found1", "user/x")],
    ids=["empty_item_id", "item_id_with_slash", "item_id_slash_only", "uid_with_slash"],
)
def test_s4_invalid_ids_are_refused_not_raised(item_id: str, claimant_uid: str) -> None:
    """Regression (S4): IDs that can't form ``{itemId}_{uid}`` give a refusal, never an error."""
    item = replace(ITEM, id=item_id)
    caller = Actor.create(claimant_uid, "Mouad")
    proposed = replace(
        CLAIM, id=f"{item_id}_{claimant_uid}", item_id=item_id, claimant_uid=claimant_uid
    )
    assert can_create_claim(caller, item, proposed, None) == Deny(
        U.INVALID_REQUEST, "claims.create.valid_ids"
    )
