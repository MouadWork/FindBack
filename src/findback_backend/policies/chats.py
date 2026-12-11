"""Chat policies: original ``firestore.rules``, ``match /chats/{claimId}``.

Chats are private: anyone but the two participants gets ``NOT_FOUND`` (section 5.7).
A participant who may see the chat but not do something gets ``FORBIDDEN`` (P3-2).

The return step follows the original ``markItemReturnedAndCloseChat``: close the
chat, then mark the item returned only if it still exists and is active. A deleted
item is skipped (D4; decision P3-6).
"""

from enum import StrEnum

from findback_backend.domain.actor import Actor
from findback_backend.domain.models import Chat, Claim, Item
from findback_backend.policies.decision import ALLOW, Decision, Deny, DenyReason
from findback_contracts.enums import ChatStatus, ClaimStatus, ItemStatus


class ItemReturnStep(StrEnum):
    """What the return step does to the item after the chat is closed."""

    MARK_RETURNED = "mark_returned"
    SKIP = "skip"


def _is_participant(actor: Actor, chat: Chat) -> bool:
    return actor.uid in chat.participants


def can_open_chat(
    actor: Actor | None, claim: Claim | None, proposed: Chat, existing: Chat | None
) -> Decision:
    """Accepting a claim opens its chat. ``claim`` is the claim as it will be after the write.

    The original checks the claim with ``getAfter``, because the claim update and the
    chat creation happen in the same batch. ``existing`` is the chat already stored
    under ``proposed.id``, if any: a chat is created only once.

    Claims are private, so anyone but the claim's finder and claimant gets
    ``NOT_FOUND`` whether the claim exists or not (section 5.7).
    """
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "chats.create.signed_in")
    if claim is None or actor.uid not in {claim.finder_uid, claim.claimant_uid}:
        return Deny(DenyReason.NOT_FOUND, "chats.create.claim_member")
    if proposed.id != claim.id or proposed.claim_id != claim.id:
        return Deny(DenyReason.INVALID_REQUEST, "chats.create.id_is_claim_id")
    if actor.uid != claim.finder_uid or proposed.finder_uid != actor.uid:
        return Deny(DenyReason.FORBIDDEN, "chats.create.caller_is_finder")
    if claim.status is not ClaimStatus.ACCEPTED:
        return Deny(DenyReason.INVALID_STATE, "chats.create.claim_accepted")
    if (proposed.finder_uid, proposed.claimant_uid, proposed.item_id) != (
        claim.finder_uid,
        claim.claimant_uid,
        claim.item_id,
    ):
        return Deny(DenyReason.FORBIDDEN, "chats.create.matches_claim")
    if proposed.finder_uid == proposed.claimant_uid:
        return Deny(DenyReason.INVALID_REQUEST, "chats.create.distinct_participants")
    if set(proposed.participants) != {proposed.finder_uid, proposed.claimant_uid}:
        return Deny(DenyReason.INVALID_REQUEST, "chats.create.participants")
    if proposed.status is not ChatStatus.OPEN:
        return Deny(DenyReason.INVALID_REQUEST, "chats.create.status_open")
    if proposed.blocked_by is not None:
        return Deny(DenyReason.INVALID_REQUEST, "chats.create.no_blocked_by")
    if existing is not None:
        return Deny(DenyReason.CLAIM_EXISTS, "chats.create.create_only")
    return ALLOW


def can_list_chats(actor: Actor | None) -> Decision:
    """``GET /chats``: callers only ever list chats they take part in."""
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "chats.list.signed_in")
    return ALLOW


def can_view_chat(actor: Actor | None, chat: Chat | None) -> Decision:
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "chats.read.signed_in")
    if chat is None or not _is_participant(actor, chat):
        return Deny(DenyReason.NOT_FOUND, "chats.read.participant")
    return ALLOW


def can_update_chat(actor: Actor | None, current: Chat | None, proposed: Chat) -> Decision:
    """Block (any participant) or close (finder only). Both need an open chat.

    Only ``status``, ``blockedBy`` and ``updatedAt`` may change.
    """
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "chats.update.signed_in")
    if current is None or not _is_participant(actor, current):
        return Deny(DenyReason.NOT_FOUND, "chats.update.participant")
    if current.status is not ChatStatus.OPEN:
        return Deny(DenyReason.INVALID_STATE, "chats.update.open_only")
    unchanged = (
        proposed.id == current.id
        and proposed.claim_id == current.claim_id
        and proposed.item_id == current.item_id
        and proposed.item_title == current.item_title
        and proposed.participants == current.participants
        and proposed.finder_uid == current.finder_uid
        and proposed.claimant_uid == current.claimant_uid
        and proposed.created_at == current.created_at
    )
    if not unchanged:
        return Deny(DenyReason.FORBIDDEN, "chats.update.immutable_fields")
    if proposed.status is ChatStatus.BLOCKED:
        if proposed.blocked_by != actor.uid:
            return Deny(DenyReason.FORBIDDEN, "chats.update.blocked_by_caller")
        return ALLOW
    if proposed.status is ChatStatus.CLOSED:
        if actor.uid != current.finder_uid:
            return Deny(DenyReason.FORBIDDEN, "chats.update.close_finder_only")
        return ALLOW
    return Deny(DenyReason.INVALID_REQUEST, "chats.update.transition")


def item_return_step(actor: Actor, chat: Chat, item: Item | None) -> ItemReturnStep | Deny:
    """The item half of ``POST /chats/{id}/return``, after ``can_update_chat`` allowed closing.

    The item write itself must also pass ``can_update_item``.
    """
    if item is None:
        return ItemReturnStep.SKIP  # deleted item (D4): only the chat is closed
    if item.id != chat.item_id:
        return Deny(DenyReason.INVALID_REQUEST, "chats.return.item_matches_chat")
    if item.owner_uid != actor.uid:
        # The original's batch would be refused as a whole by the item rules.
        return Deny(DenyReason.FORBIDDEN, "chats.return.item_owner")
    if item.status is not ItemStatus.ACTIVE:
        return ItemReturnStep.SKIP
    return ItemReturnStep.MARK_RETURNED


def can_delete_chat(actor: Actor | None, chat: Chat | None) -> Decision:
    """Chats are never deleted (``allow delete: if false``)."""
    del actor, chat
    return Deny(DenyReason.FORBIDDEN, "chats.delete.never")
