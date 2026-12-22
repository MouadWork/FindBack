"""Item policies: original ``firestore.rules``, ``match /items/{itemId}``.

Items are public, so a signed-in caller who is not the owner gets ``FORBIDDEN``
rather than ``NOT_FOUND``. An item that is ``returned`` stays returned; its owner may
still edit its other fields, as in the original (decision P3-3).
"""

from findback_backend.domain.actor import Actor
from findback_backend.domain.models import Item
from findback_backend.policies.decision import ALLOW, Decision, Deny, DenyReason
from findback_contracts.enums import ItemStatus


def can_read_item(actor: Actor | None, item: Item | None) -> Decision:
    """Anyone may read an item, signed in or not (``allow read: if true``)."""
    del actor  # public
    if item is None:
        return Deny(DenyReason.NOT_FOUND, "items.read.exists")
    return ALLOW


def can_list_own_items(actor: Actor | None) -> Decision:
    """``GET /me/items``."""
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "items.list_own.signed_in")
    return ALLOW


def can_create_item(actor: Actor | None, proposed: Item) -> Decision:
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "items.create.signed_in")
    if proposed.owner_uid != actor.uid:
        return Deny(DenyReason.FORBIDDEN, "items.create.owner_is_caller")
    if proposed.status is not ItemStatus.ACTIVE:
        return Deny(DenyReason.INVALID_REQUEST, "items.create.status_active")
    return ALLOW


def can_update_item(actor: Actor | None, current: Item | None, proposed: Item) -> Decision:
    """Full replace (``PUT /items/{id}``), also used when an item is marked returned."""
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "items.update.signed_in")
    if current is None:
        return Deny(DenyReason.NOT_FOUND, "items.update.exists")
    if current.owner_uid != actor.uid:
        return Deny(DenyReason.FORBIDDEN, "items.update.owner")
    if proposed.id != current.id:
        return Deny(DenyReason.INVALID_REQUEST, "items.update.same_document")
    if (proposed.owner_uid, proposed.type, proposed.created_at) != (
        current.owner_uid,
        current.type,
        current.created_at,
    ):
        return Deny(DenyReason.FORBIDDEN, "items.update.immutable_fields")
    if current.status is ItemStatus.RETURNED and proposed.status is not ItemStatus.RETURNED:
        return Deny(DenyReason.INVALID_STATE, "items.update.returned_is_final")
    return ALLOW


def can_delete_item(actor: Actor | None, current: Item | None) -> Decision:
    """Deleting removes the item and its secret; claims and chats stay (D4)."""
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "items.delete.signed_in")
    if current is None:
        return Deny(DenyReason.NOT_FOUND, "items.delete.exists")
    if current.owner_uid != actor.uid:
        return Deny(DenyReason.FORBIDDEN, "items.delete.owner")
    return ALLOW
