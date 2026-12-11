"""Notification policies (architecture sections 5.7 and 7.5; new, no original rule).

Notifications are private: anyone but the recipient gets ``NOT_FOUND``. Only the
server creates them, inside the transaction that triggers them (Phase 9), so there
is no client-facing create policy.
"""

from findback_backend.domain.actor import Actor
from findback_backend.domain.models import Notification
from findback_backend.policies.decision import ALLOW, Decision, Deny, DenyReason


def can_list_notifications(actor: Actor | None) -> Decision:
    """``GET /notifications`` and ``GET /notifications/unread-count``: own only."""
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "notifications.list.signed_in")
    return ALLOW


def can_mark_notification_read(actor: Actor | None, notification: Notification | None) -> Decision:
    """``POST /notifications/{id}/read``."""
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "notifications.mark_read.signed_in")
    if notification is None or notification.recipient_uid != actor.uid:
        return Deny(DenyReason.NOT_FOUND, "notifications.mark_read.recipient")
    return ALLOW
