"""Matching policy (architecture sections 7.3 and 8.5; decision A2).

Matching stays public, as in the original Matches page: anyone may rank matches for
any item. The endpoint is rate limited (``api/rate_limit.py``).

Candidates are active items of the opposite type, never the source item itself.
"""

from findback_backend.domain.actor import Actor
from findback_backend.domain.models import Item
from findback_backend.policies.decision import ALLOW, Decision, Deny, DenyReason
from findback_contracts.enums import ItemStatus


def can_request_matches(actor: Actor | None, source: Item | None) -> Decision:
    del actor  # public (A2)
    if source is None:
        return Deny(DenyReason.NOT_FOUND, "matches.request.source_exists")
    return ALLOW


def is_match_candidate(source: Item, candidate: Item) -> bool:
    return (
        candidate.id != source.id
        and candidate.status is ItemStatus.ACTIVE
        and candidate.type is not source.type
    )
