"""Logout tickets (architecture section 5.4): signed, 60 seconds, usable once.

``POST /auth/logout`` revokes the user's sessions and then issues a ticket: an HMAC
token (``TokenSigner``, purpose ``LOGOUT_TICKET``) holding the uid, an expiry 60 s
ahead and a random token ID. ``GET /auth/logout/complete`` opens it here (signature,
purpose, expiry, contents); single use is enforced by recording the token ID's hash
in Firestore (``services.auth_tickets``, decision D8-1).
"""

from dataclasses import dataclass
from typing import TypeIs

from findback_backend.security.tokens import InvalidTokenError, TokenPurpose, TokenSigner

LOGOUT_TICKET_TTL_SECONDS = 60
MAX_UID_LENGTH = 128  # Firebase's uid limit


class InvalidLogoutTicketError(Exception):
    """The ticket was refused. The message is a fixed label, safe to log."""


@dataclass(frozen=True)
class LogoutTicket:
    uid: str
    token_id: str  # random; only its hash is ever stored
    expires_at: int  # seconds since the epoch


def _valid_uid(uid: object) -> TypeIs[str]:
    return isinstance(uid, str) and 0 < len(uid) <= MAX_UID_LENGTH


def issue_logout_ticket(signer: TokenSigner, uid: str) -> str:
    if not _valid_uid(uid):
        raise ValueError("a logout ticket needs a uid of 1-128 characters")
    return signer.sign(TokenPurpose.LOGOUT_TICKET, LOGOUT_TICKET_TTL_SECONDS, {"uid": uid})


def open_logout_ticket(signer: TokenSigner, ticket: object) -> LogoutTicket:
    try:
        verified = signer.verify(ticket, TokenPurpose.LOGOUT_TICKET)
    except InvalidTokenError as exc:
        raise InvalidLogoutTicketError(f"ticket {exc.reason}") from None
    uid = verified.data.get("uid")
    if set(verified.data) != {"uid"} or not _valid_uid(uid):
        raise InvalidLogoutTicketError("ticket contents")
    return LogoutTicket(uid=uid, token_id=verified.token_id, expires_at=verified.expires_at)
