"""Claim policies: original ``firestore.rules``, ``match /claims/{claimId}``.

Covers the found-only, no-self-claim, forged-finder and terminal-state cases. Claims
are private: anyone but the claimant and the finder gets ``NOT_FOUND`` (section 5.7).
The claimant may see the claim but not decide it, so that is ``FORBIDDEN`` (P3-2).

New compared with the original: the number of answers must equal the number of the
item's questions (architecture section 7.2, D5; decision P3-4).
"""

from findback_backend.domain.actor import Actor
from findback_backend.domain.ids import claim_id
from findback_backend.domain.models import Claim, Item
from findback_backend.policies.decision import ALLOW, Decision, Deny, DenyReason
from findback_contracts.enums import ClaimStatus, ItemStatus, ItemType

_DECISIONS = frozenset({ClaimStatus.ACCEPTED, ClaimStatus.REJECTED})


def _is_member(actor: Actor, claim: Claim) -> bool:
    return actor.uid in {claim.claimant_uid, claim.finder_uid}


def can_create_claim(
    actor: Actor | None, item: Item | None, proposed: Claim, existing: Claim | None
) -> Decision:
    """``existing`` is the document already stored under ``proposed.id``, if any."""
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "claims.create.signed_in")
    if item is None:
        return Deny(DenyReason.NOT_FOUND, "claims.create.item_exists")
    if proposed.item_id != item.id:
        return Deny(DenyReason.INVALID_REQUEST, "claims.create.item_id_matches")
    if proposed.claimant_uid != actor.uid:
        return Deny(DenyReason.FORBIDDEN, "claims.create.claimant_is_caller")
    try:
        expected_id = claim_id(item.id, actor.uid)
    except ValueError:
        # An empty ID, or one containing "/", can't form a claim document ID.
        return Deny(DenyReason.INVALID_REQUEST, "claims.create.valid_ids")
    if proposed.id != expected_id:
        return Deny(DenyReason.INVALID_REQUEST, "claims.create.id_format")
    if item.type is not ItemType.FOUND:
        return Deny(DenyReason.INVALID_STATE, "claims.create.found_only")
    if item.status is not ItemStatus.ACTIVE:
        return Deny(DenyReason.INVALID_STATE, "claims.create.item_active")
    if item.owner_uid == actor.uid or proposed.finder_uid == actor.uid:
        return Deny(DenyReason.FORBIDDEN, "claims.create.no_self_claim")
    if proposed.finder_uid != item.owner_uid:
        return Deny(DenyReason.FORBIDDEN, "claims.create.finder_is_owner")
    if proposed.status is not ClaimStatus.PENDING:
        return Deny(DenyReason.INVALID_REQUEST, "claims.create.status_pending")
    if len(proposed.answers) != len(item.questions):
        return Deny(DenyReason.INVALID_REQUEST, "claims.create.answers_match_questions")
    if existing is not None:
        return Deny(DenyReason.CLAIM_EXISTS, "claims.create.create_only")
    return ALLOW


def can_list_claims(actor: Actor | None) -> Decision:
    """``GET /claims?role=finder|claimant``: callers only ever list their own side."""
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "claims.list.signed_in")
    return ALLOW


def can_view_claim(actor: Actor | None, claim: Claim | None) -> Decision:
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "claims.read.signed_in")
    if claim is None or not _is_member(actor, claim):
        return Deny(DenyReason.NOT_FOUND, "claims.read.member")
    return ALLOW


def can_decide_claim(actor: Actor | None, current: Claim | None, proposed: Claim) -> Decision:
    """Accept or reject. Only ``status`` and ``updatedAt`` may change."""
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "claims.decide.signed_in")
    if current is None or not _is_member(actor, current):
        return Deny(DenyReason.NOT_FOUND, "claims.decide.member")
    if current.finder_uid != actor.uid:
        return Deny(DenyReason.FORBIDDEN, "claims.decide.finder_only")
    if current.status is not ClaimStatus.PENDING:
        return Deny(DenyReason.INVALID_STATE, "claims.decide.pending_only")
    unchanged = (
        proposed.id == current.id
        and proposed.item_id == current.item_id
        and proposed.item_title == current.item_title
        and proposed.claimant_uid == current.claimant_uid
        and proposed.claimant_name == current.claimant_name
        and proposed.finder_uid == current.finder_uid
        and proposed.answers == current.answers
        and proposed.created_at == current.created_at
    )
    if not unchanged:
        return Deny(DenyReason.FORBIDDEN, "claims.decide.immutable_fields")
    if proposed.status not in _DECISIONS:
        return Deny(DenyReason.INVALID_REQUEST, "claims.decide.decision_value")
    return ALLOW


def can_delete_claim(actor: Actor | None, claim: Claim | None) -> Decision:
    """Claims are never deleted (``allow delete: if false``)."""
    del actor, claim
    return Deny(DenyReason.FORBIDDEN, "claims.delete.never")
