"""Logout tickets (auth/logout_tickets.py, architecture section 5.4)."""

import pytest

from findback_backend.auth.google_oauth import new_oauth_start, seal_oauth_start
from findback_backend.auth.logout_tickets import (
    LOGOUT_TICKET_TTL_SECONDS,
    InvalidLogoutTicketError,
    issue_logout_ticket,
    open_logout_ticket,
)
from findback_backend.security.tokens import TokenPurpose, TokenSigner
from tests.fakes.clock import FakeClock


def signer(clock: FakeClock | None = None, key: bytes = b"k" * 32) -> TokenSigner:
    return TokenSigner({"k1": key}, "k1", clock=clock or FakeClock())


def test_ticket_round_trips_with_uid_expiry_and_a_random_id() -> None:
    clock = FakeClock()
    tokens = signer(clock)
    ticket = open_logout_ticket(tokens, issue_logout_ticket(tokens, "u1"))
    assert ticket.uid == "u1"
    assert (
        ticket.expires_at
        == clock.now_ms() // 1000 + LOGOUT_TICKET_TTL_SECONDS
        == (clock.now_ms() // 1000 + 60)
    )
    other = open_logout_ticket(tokens, issue_logout_ticket(tokens, "u1"))
    assert len(ticket.token_id) >= 22
    assert other.token_id != ticket.token_id


def test_ticket_expires_after_sixty_seconds() -> None:
    clock = FakeClock()
    tokens = signer(clock)
    raw = issue_logout_ticket(tokens, "u1")
    clock.advance(60 * 1000 - 1)
    open_logout_ticket(tokens, raw)
    clock.advance(1)
    with pytest.raises(InvalidLogoutTicketError, match="ticket expired"):
        open_logout_ticket(tokens, raw)


def test_tampered_ticket_is_refused() -> None:
    tokens = signer()
    version, key_id, body, signature = issue_logout_ticket(tokens, "u1").split(".")
    flipped = body[:-2] + ("A" if body[-2] != "A" else "B") + body[-1]
    with pytest.raises(InvalidLogoutTicketError, match="ticket"):
        open_logout_ticket(tokens, f"{version}.{key_id}.{flipped}.{signature}")


def test_ticket_signed_with_another_key_is_refused() -> None:
    raw = issue_logout_ticket(signer(key=b"x" * 32), "u1")
    with pytest.raises(InvalidLogoutTicketError, match="ticket bad_signature"):
        open_logout_ticket(signer(), raw)


def test_oauth_state_cookie_is_not_a_logout_ticket() -> None:
    tokens = signer()
    with pytest.raises(InvalidLogoutTicketError, match="ticket bad_signature"):
        open_logout_ticket(tokens, seal_oauth_start(tokens, new_oauth_start()))


@pytest.mark.parametrize(
    "data",
    [{}, {"uid": ""}, {"uid": 7}, {"uid": "u" * 129}, {"uid": "u1", "next": "x"}],
)
def test_ticket_with_unexpected_contents_is_refused(data: dict[str, object]) -> None:
    tokens = signer()
    with pytest.raises(InvalidLogoutTicketError, match="ticket contents"):
        open_logout_ticket(tokens, tokens.sign(TokenPurpose.LOGOUT_TICKET, 60, data))


@pytest.mark.parametrize("raw", [None, "", "garbage", 12, "v1.k1.e30.AAAA"])
def test_malformed_ticket_is_refused(raw: object) -> None:
    with pytest.raises(InvalidLogoutTicketError):
        open_logout_ticket(signer(), raw)


def test_ticket_messages_never_hold_the_ticket() -> None:
    raw = issue_logout_ticket(signer(key=b"x" * 32), "u1")
    with pytest.raises(InvalidLogoutTicketError) as info:
        open_logout_ticket(signer(), raw)
    assert raw not in str(info.value)
    assert info.value.__cause__ is None


@pytest.mark.parametrize("uid", ["", "u" * 129])
def test_ticket_needs_a_valid_uid(uid: str) -> None:
    with pytest.raises(ValueError, match="uid of 1-128"):
        issue_logout_ticket(signer(), uid)


def test_longest_uid_is_accepted() -> None:
    tokens = signer()
    assert open_logout_ticket(tokens, issue_logout_ticket(tokens, "u" * 128)).uid == "u" * 128
