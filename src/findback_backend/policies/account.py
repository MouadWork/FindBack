"""Account policies (amendment AD1, owner decision Q2 option c; new, no original rule).

Only the signed-in user can export or delete their own account. There is no target
document to check: both operations act on ``actor.uid`` and nothing else.
"""

from findback_backend.domain.actor import Actor
from findback_backend.policies.decision import ALLOW, Decision, Deny, DenyReason


def can_export_account(actor: Actor | None) -> Decision:
    """``GET /me/export``: own data only."""
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "account.export.signed_in")
    return ALLOW


def can_delete_account(actor: Actor | None) -> Decision:
    """``POST /me/delete``: own account only."""
    if actor is None:
        return Deny(DenyReason.UNAUTHENTICATED, "account.delete.signed_in")
    return ALLOW
