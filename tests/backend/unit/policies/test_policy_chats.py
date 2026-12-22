"""Allow/deny table for chat policies (original ``match /chats/{claimId}``)."""

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest

from findback_backend.domain.models import Chat, Claim
from findback_backend.policies.chats import (
    ItemReturnStep,
    can_delete_chat,
    can_list_chats,
    can_open_chat,
    can_update_chat,
    can_view_chat,
    item_return_step,
)
from findback_backend.policies.decision import ALLOW, Decision, Deny, DenyReason
from findback_contracts.enums import ChatStatus, ClaimStatus, ItemStatus
from tests.backend.unit.policies._samples import (
    ANONYMOUS,
    ATTACKER,
    ATTACKER_UID,
    CLAIMANT,
    CLAIMANT_UID,
    FINDER,
    FINDER_UID,
    NOW,
    chat,
    claim,
    found_item,
)

ITEM = found_item()
PENDING = claim(ITEM)
ACCEPTED = replace(PENDING, status=ClaimStatus.ACCEPTED)
CHAT = chat(ACCEPTED)
BLOCKED_BY_CLAIMANT = replace(
    CHAT, status=ChatStatus.BLOCKED, blocked_by=CLAIMANT_UID, updated_at=NOW + 4000
)
BLOCKED_BY_FINDER = replace(BLOCKED_BY_CLAIMANT, blocked_by=FINDER_UID)
CLOSED = replace(CHAT, status=ChatStatus.CLOSED, updated_at=NOW + 4000)
SELF_CLAIM = claim(ITEM, claimant_uid=FINDER_UID, status=ClaimStatus.ACCEPTED)
U = DenyReason

CASES: list[tuple[str, Callable[[], Decision], Decision]] = [
    # open (create)
    ("open_by_finder", lambda: can_open_chat(FINDER, ACCEPTED, CHAT, None), ALLOW),
    (
        "open_signed_out",
        lambda: can_open_chat(ANONYMOUS, ACCEPTED, CHAT, None),
        Deny(U.UNAUTHENTICATED, "chats.create.signed_in"),
    ),
    (
        "open_without_claim",
        lambda: can_open_chat(FINDER, None, CHAT, None),
        Deny(U.NOT_FOUND, "chats.create.claim_member"),
    ),
    (
        "open_with_other_id",
        lambda: can_open_chat(FINDER, ACCEPTED, replace(CHAT, id="other"), None),
        Deny(U.INVALID_REQUEST, "chats.create.id_is_claim_id"),
    ),
    (
        "open_with_other_claim_id",
        lambda: can_open_chat(FINDER, ACCEPTED, replace(CHAT, claim_id="other"), None),
        Deny(U.INVALID_REQUEST, "chats.create.id_is_claim_id"),
    ),
    (
        "open_by_claimant",
        lambda: can_open_chat(CLAIMANT, ACCEPTED, CHAT, None),
        Deny(U.FORBIDDEN, "chats.create.caller_is_finder"),
    ),
    (
        "open_by_claimant_posing_as_finder",
        lambda: can_open_chat(CLAIMANT, ACCEPTED, replace(CHAT, finder_uid=CLAIMANT_UID), None),
        Deny(U.FORBIDDEN, "chats.create.caller_is_finder"),
    ),
    (
        "open_by_finder_naming_other_finder",
        lambda: can_open_chat(FINDER, ACCEPTED, replace(CHAT, finder_uid=ATTACKER_UID), None),
        Deny(U.FORBIDDEN, "chats.create.caller_is_finder"),
    ),
    (
        "open_by_attacker",
        lambda: can_open_chat(ATTACKER, ACCEPTED, CHAT, None),
        Deny(U.NOT_FOUND, "chats.create.claim_member"),
    ),
    (
        "open_for_pending_claim",
        lambda: can_open_chat(FINDER, PENDING, CHAT, None),
        Deny(U.INVALID_STATE, "chats.create.claim_accepted"),
    ),
    (
        "open_for_rejected_claim",
        lambda: can_open_chat(FINDER, replace(PENDING, status=ClaimStatus.REJECTED), CHAT, None),
        Deny(U.INVALID_STATE, "chats.create.claim_accepted"),
    ),
    (
        "open_with_other_claimant",
        lambda: can_open_chat(
            FINDER,
            ACCEPTED,
            replace(CHAT, claimant_uid=ATTACKER_UID, participants=(FINDER_UID, ATTACKER_UID)),
            None,
        ),
        Deny(U.FORBIDDEN, "chats.create.matches_claim"),
    ),
    (
        "open_with_other_item",
        lambda: can_open_chat(FINDER, ACCEPTED, replace(CHAT, item_id="found2"), None),
        Deny(U.FORBIDDEN, "chats.create.matches_claim"),
    ),
    (
        "open_with_same_user_twice",
        lambda: can_open_chat(FINDER, SELF_CLAIM, chat(SELF_CLAIM), None),
        Deny(U.INVALID_REQUEST, "chats.create.distinct_participants"),
    ),
    (
        "open_with_outsider_participant",
        lambda: can_open_chat(
            FINDER, ACCEPTED, replace(CHAT, participants=(FINDER_UID, ATTACKER_UID)), None
        ),
        Deny(U.INVALID_REQUEST, "chats.create.participants"),
    ),
    (
        "open_with_finder_listed_twice",
        lambda: can_open_chat(
            FINDER, ACCEPTED, replace(CHAT, participants=(FINDER_UID, FINDER_UID)), None
        ),
        Deny(U.INVALID_REQUEST, "chats.create.participants"),
    ),
    (
        "open_already_closed",
        lambda: can_open_chat(FINDER, ACCEPTED, replace(CHAT, status=ChatStatus.CLOSED), None),
        Deny(U.INVALID_REQUEST, "chats.create.status_open"),
    ),
    (
        "open_already_blocked",
        lambda: can_open_chat(FINDER, ACCEPTED, replace(CHAT, blocked_by=FINDER_UID), None),
        Deny(U.INVALID_REQUEST, "chats.create.no_blocked_by"),
    ),
    (
        "open_twice",
        lambda: can_open_chat(FINDER, ACCEPTED, CHAT, CHAT),
        Deny(U.CLAIM_EXISTS, "chats.create.create_only"),
    ),
    # list and read
    ("list_signed_in", lambda: can_list_chats(CLAIMANT), ALLOW),
    (
        "list_signed_out",
        lambda: can_list_chats(ANONYMOUS),
        Deny(U.UNAUTHENTICATED, "chats.list.signed_in"),
    ),
    ("read_finder", lambda: can_view_chat(FINDER, CHAT), ALLOW),
    ("read_claimant", lambda: can_view_chat(CLAIMANT, CHAT), ALLOW),
    (
        "read_signed_out",
        lambda: can_view_chat(ANONYMOUS, CHAT),
        Deny(U.UNAUTHENTICATED, "chats.read.signed_in"),
    ),
    (
        "read_attacker",
        lambda: can_view_chat(ATTACKER, CHAT),
        Deny(U.NOT_FOUND, "chats.read.participant"),
    ),
    (
        "read_missing",
        lambda: can_view_chat(FINDER, None),
        Deny(U.NOT_FOUND, "chats.read.participant"),
    ),
    # update: block and close
    ("block_by_claimant", lambda: can_update_chat(CLAIMANT, CHAT, BLOCKED_BY_CLAIMANT), ALLOW),
    ("block_by_finder", lambda: can_update_chat(FINDER, CHAT, BLOCKED_BY_FINDER), ALLOW),
    ("close_by_finder", lambda: can_update_chat(FINDER, CHAT, CLOSED), ALLOW),
    (
        "update_signed_out",
        lambda: can_update_chat(ANONYMOUS, CHAT, CLOSED),
        Deny(U.UNAUTHENTICATED, "chats.update.signed_in"),
    ),
    (
        "update_missing",
        lambda: can_update_chat(FINDER, None, CLOSED),
        Deny(U.NOT_FOUND, "chats.update.participant"),
    ),
    (
        "block_by_attacker",
        lambda: can_update_chat(
            ATTACKER, CHAT, replace(BLOCKED_BY_CLAIMANT, blocked_by=ATTACKER_UID)
        ),
        Deny(U.NOT_FOUND, "chats.update.participant"),
    ),
    (
        "close_blocked_chat",
        lambda: can_update_chat(FINDER, BLOCKED_BY_CLAIMANT, CLOSED),
        Deny(U.INVALID_STATE, "chats.update.open_only"),
    ),
    (
        "block_closed_chat",
        lambda: can_update_chat(CLAIMANT, CLOSED, BLOCKED_BY_CLAIMANT),
        Deny(U.INVALID_STATE, "chats.update.open_only"),
    ),
    (
        "unblock",
        lambda: can_update_chat(CLAIMANT, BLOCKED_BY_CLAIMANT, CHAT),
        Deny(U.INVALID_STATE, "chats.update.open_only"),
    ),
    (
        "block_in_other_users_name",
        lambda: can_update_chat(CLAIMANT, CHAT, BLOCKED_BY_FINDER),
        Deny(U.FORBIDDEN, "chats.update.blocked_by_caller"),
    ),
    (
        "block_without_blocked_by",
        lambda: can_update_chat(CLAIMANT, CHAT, replace(BLOCKED_BY_CLAIMANT, blocked_by=None)),
        Deny(U.FORBIDDEN, "chats.update.blocked_by_caller"),
    ),
    (
        "close_by_claimant",
        lambda: can_update_chat(CLAIMANT, CHAT, CLOSED),
        Deny(U.FORBIDDEN, "chats.update.close_finder_only"),
    ),
    (
        "update_staying_open",
        lambda: can_update_chat(FINDER, CHAT, replace(CHAT, updated_at=NOW + 9000)),
        Deny(U.INVALID_REQUEST, "chats.update.transition"),
    ),
    # delete
    (
        "delete_finder",
        lambda: can_delete_chat(FINDER, CHAT),
        Deny(U.FORBIDDEN, "chats.delete.never"),
    ),
    (
        "delete_claimant",
        lambda: can_delete_chat(CLAIMANT, CHAT),
        Deny(U.FORBIDDEN, "chats.delete.never"),
    ),
]


@pytest.mark.parametrize(("check", "expected"), [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_chat_policy(check: Callable[[], Decision], expected: Decision) -> None:
    assert check() == expected


@pytest.mark.parametrize(
    "change",
    [
        {"id": "other"},
        {"claim_id": "other"},
        {"item_id": "found2"},
        {"item_title": "Changed"},
        {"participants": (FINDER_UID, ATTACKER_UID)},
        {"finder_uid": CLAIMANT_UID},
        {"claimant_uid": ATTACKER_UID},
        {"created_at": NOW + 5},
    ],
    ids=lambda change: next(iter(change)),
)
def test_an_update_changes_only_status_blocked_by_and_update_time(change: dict[str, Any]) -> None:
    assert can_update_chat(FINDER, CHAT, replace(CLOSED, **change)) == Deny(
        U.FORBIDDEN, "chats.update.immutable_fields"
    )


RETURN_CASES: list[tuple[str, Callable[[], ItemReturnStep | Deny], ItemReturnStep | Deny]] = [
    ("active_item", lambda: item_return_step(FINDER, CHAT, ITEM), ItemReturnStep.MARK_RETURNED),
    (
        "already_returned",
        lambda: item_return_step(FINDER, CHAT, replace(ITEM, status=ItemStatus.RETURNED)),
        ItemReturnStep.SKIP,
    ),
    ("deleted_item", lambda: item_return_step(FINDER, CHAT, None), ItemReturnStep.SKIP),
    (
        "item_of_other_chat",
        lambda: item_return_step(FINDER, CHAT, found_item("found2")),
        Deny(U.INVALID_REQUEST, "chats.return.item_matches_chat"),
    ),
    (
        "item_owned_by_someone_else",
        lambda: item_return_step(FINDER, CHAT, found_item(owner_uid=ATTACKER_UID)),
        Deny(U.FORBIDDEN, "chats.return.item_owner"),
    ),
]


@pytest.mark.parametrize(
    ("check", "expected"), [c[1:] for c in RETURN_CASES], ids=[c[0] for c in RETURN_CASES]
)
def test_item_return_step(
    check: Callable[[], ItemReturnStep | Deny], expected: ItemReturnStep | Deny
) -> None:
    """Original ``markItemReturnedAndCloseChat``: the item changes only if it is active (P3-6)."""
    assert check() == expected


@pytest.mark.parametrize(
    "stored", [PENDING, ACCEPTED, replace(PENDING, status=ClaimStatus.REJECTED), SELF_CLAIM]
)
@pytest.mark.parametrize("existing", [None, CHAT])
def test_s1_non_members_cannot_tell_whether_a_claim_exists(
    stored: Claim, existing: Chat | None
) -> None:
    """Regression (S1): a stranger gets the same answer as for a missing claim (section 5.7).

    This holds whatever the claim's state, and even if the chat already exists.
    """
    missing = can_open_chat(ATTACKER, None, CHAT, None)
    assert missing == Deny(U.NOT_FOUND, "chats.create.claim_member")
    assert can_open_chat(ATTACKER, stored, CHAT, existing) == missing
    assert can_open_chat(ATTACKER, stored, chat(stored), existing) == missing


@pytest.mark.parametrize(
    "existing",
    [CHAT, BLOCKED_BY_CLAIMANT, CLOSED],
    ids=["open", "blocked", "closed"],
)
def test_s2_a_chat_is_opened_only_once(existing: Chat) -> None:
    """Regression (S2): a stored chat, in any state, is never replaced by a new one."""
    assert can_open_chat(FINDER, ACCEPTED, CHAT, None) == ALLOW
    assert can_open_chat(FINDER, ACCEPTED, CHAT, existing) == Deny(
        U.CLAIM_EXISTS, "chats.create.create_only"
    )
