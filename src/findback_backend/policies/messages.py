"""Chat message policies: original ``firestore.rules``, ``match /messages/{messageId}``.

Messages are private: anyone but the chat's participants gets ``NOT_FOUND``.
A blocked or closed chat accepts no new messages. Messages are never changed or
deleted.
"""

from findback_backend.domain.actor import Actor
from findback_backend.domain.models import Chat, ChatMessage
from findback_backend.policies.decision import ALLOW, Decision, Deny, DenyReason
from findback_contracts.enums import ChatStatus


def can_read_messages(actor: Actor | None, chat: Chat | None) -> Decision:
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "messages.read.signed_in")
    if chat is None or actor.uid not in chat.participants:
        return Deny(DenyReason.NOT_FOUND, "messages.read.participant")
    return ALLOW


def can_send_message(actor: Actor | None, chat: Chat | None, proposed: ChatMessage) -> Decision:
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "messages.create.signed_in")
    if chat is None or actor.uid not in chat.participants:
        return Deny(DenyReason.NOT_FOUND, "messages.create.participant")
    if proposed.sender_uid != actor.uid:
        return Deny(DenyReason.FORBIDDEN, "messages.create.sender_is_caller")
    if chat.status is not ChatStatus.OPEN:
        return Deny(DenyReason.INVALID_STATE, "messages.create.chat_open")
    return ALLOW


def can_change_message(actor: Actor | None, message: ChatMessage | None) -> Decision:
    """Messages are never edited or deleted (``allow update, delete: if false``)."""
    del actor, message
    return Deny(DenyReason.FORBIDDEN, "messages.change.never")
