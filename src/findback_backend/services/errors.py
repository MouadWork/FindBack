"""The one error type services raise (decision P4-9).

A ``ServiceError`` carries the policy's ``DenyReason`` (mapped to an HTTP status in
Phase 5), the rule ID and, for the cases the architecture names, a public
``ErrorCode``. The rule ID is for logs and tests only and must never be sent to a
client (audit note S5).
"""

from typing import NoReturn

from findback_backend.policies.decision import Decision, Deny, DenyReason
from findback_contracts.errors import ErrorCode

_CODES = {DenyReason.CLAIM_EXISTS: ErrorCode.CLAIM_EXISTS}


class ServiceError(Exception):
    def __init__(self, reason: DenyReason, rule: str, code: ErrorCode | None = None) -> None:
        super().__init__(f"{reason.value}: {rule}")
        self.reason = reason
        self.rule = rule
        self.code = code

    @classmethod
    def from_deny(cls, deny: Deny) -> "ServiceError":
        return cls(deny.reason, deny.rule, _CODES.get(deny.reason))


def deny(deny_: Deny) -> NoReturn:
    raise ServiceError.from_deny(deny_)


def check(decision: Decision) -> None:
    """Raise ``ServiceError`` if a policy refused the request."""
    if isinstance(decision, Deny):
        deny(decision)
