"""Item secret policies: original ``firestore.rules``, ``match /itemSecrets/{itemId}``.

Secrets are private, so anyone but the item's owner gets ``NOT_FOUND`` (section 5.7).
"""

from findback_backend.domain.actor import Actor
from findback_backend.domain.models import Item, ItemSecret
from findback_backend.policies.decision import ALLOW, Decision, Deny, DenyReason


def can_read_secret(actor: Actor | None, secret: ItemSecret | None) -> Decision:
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "secrets.read.signed_in")
    if secret is None or secret.owner_uid != actor.uid:
        return Deny(DenyReason.NOT_FOUND, "secrets.read.owner")
    return ALLOW


def can_write_secret(actor: Actor | None, item: Item | None, proposed: ItemSecret) -> Decision:
    """Create or replace. ``item`` is the item as it will be after the write.

    The original checks the item with ``getAfter``, so a secret can be written in the
    same batch that creates its item.
    """
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "secrets.write.signed_in")
    if item is None:
        return Deny(DenyReason.NOT_FOUND, "secrets.write.item_exists")
    if item.owner_uid != actor.uid:
        return Deny(DenyReason.NOT_FOUND, "secrets.write.item_owner")
    if proposed.item_id != item.id:
        return Deny(DenyReason.INVALID_REQUEST, "secrets.write.item_id_matches")
    if proposed.owner_uid != actor.uid:
        return Deny(DenyReason.FORBIDDEN, "secrets.write.owner_is_caller")
    return ALLOW


def can_delete_secret(actor: Actor | None, secret: ItemSecret | None) -> Decision:
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "secrets.delete.signed_in")
    if secret is None or secret.owner_uid != actor.uid:
        return Deny(DenyReason.NOT_FOUND, "secrets.delete.owner")
    return ALLOW
