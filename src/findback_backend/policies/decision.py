"""Policy results (architecture section 7.3, decision P3-1).

A ``Deny`` carries a ``DenyReason``, which Phase 5 maps to an HTTP status, and the
ID of the rule that refused the request. Rule IDs are written ``area.action.check``.
They are for logs and tests only and are never shown to users.

Reasons:

* ``UNAUTHENTICATED``: the caller is not signed in (401).
* ``NOT_FOUND``: the document doesn't exist, or it is private and the caller is not
  a member, so its existence is not revealed (404, section 5.7).
* ``FORBIDDEN``: the caller may see the document but not do this (403, P3-2).
* ``INVALID_STATE``: the *stored* document's state doesn't allow this, for example
  deciding a claim that is no longer pending.
* ``INVALID_REQUEST``: the *proposed* write doesn't fit, for example a claim whose
  number of answers differs from the item's number of questions, or a new document
  with the wrong starting status.
* ``CLAIM_EXISTS``: the claim, or the chat opened for it, already exists
  (``409 claim_exists``).
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Final


class DenyReason(StrEnum):
    UNAUTHENTICATED = "unauthenticated"
    NOT_FOUND = "not_found"
    FORBIDDEN = "forbidden"
    INVALID_STATE = "invalid_state"
    INVALID_REQUEST = "invalid_request"
    CLAIM_EXISTS = "claim_exists"


@dataclass(frozen=True, slots=True)
class Allow:
    def __bool__(self) -> bool:
        return True


@dataclass(frozen=True, slots=True)
class Deny:
    reason: DenyReason
    rule: str

    def __bool__(self) -> bool:
        return False


type Decision = Allow | Deny

ALLOW: Final = Allow()
