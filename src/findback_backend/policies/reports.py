"""Report policies: original ``firestore.rules``, ``match /reports/{reportId}``.

Reports are create-only. Nobody reads, edits or deletes them through the app. As in
the original, the reported item or chat is not checked for existence (P3-5).
"""

from findback_backend.domain.actor import Actor
from findback_backend.domain.models import Report
from findback_backend.policies.decision import ALLOW, Decision, Deny, DenyReason


def can_create_report(actor: Actor | None, proposed: Report) -> Decision:
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "reports.create.signed_in")
    if proposed.reporter_uid != actor.uid:
        return Deny(DenyReason.FORBIDDEN, "reports.create.reporter_is_caller")
    return ALLOW


def can_read_report(actor: Actor | None, report: Report | None) -> Decision:
    """``allow read: if false``."""
    del actor, report
    return Deny(DenyReason.FORBIDDEN, "reports.read.never")


def can_change_report(actor: Actor | None, report: Report | None) -> Decision:
    """``allow update, delete: if false``."""
    del actor, report
    return Deny(DenyReason.FORBIDDEN, "reports.change.never")
