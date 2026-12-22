"""Allow/deny table for item secret policies (original ``match /itemSecrets/{itemId}``)."""

from collections.abc import Callable
from dataclasses import replace

import pytest

from findback_backend.policies.decision import ALLOW, Decision, Deny, DenyReason
from findback_backend.policies.secrets import can_delete_secret, can_read_secret, can_write_secret
from tests.backend.unit.policies._samples import (
    ANONYMOUS,
    ATTACKER,
    ATTACKER_UID,
    CLAIMANT,
    FINDER,
    found_item,
    secret,
)

ITEM = found_item()
SECRET = secret()
U = DenyReason

CASES: list[tuple[str, Callable[[], Decision], Decision]] = [
    # read
    ("read_owner", lambda: can_read_secret(FINDER, SECRET), ALLOW),
    (
        "read_signed_out",
        lambda: can_read_secret(ANONYMOUS, SECRET),
        Deny(U.UNAUTHENTICATED, "secrets.read.signed_in"),
    ),
    (
        "read_claimant",
        lambda: can_read_secret(CLAIMANT, SECRET),
        Deny(U.NOT_FOUND, "secrets.read.owner"),
    ),
    (
        "read_attacker",
        lambda: can_read_secret(ATTACKER, SECRET),
        Deny(U.NOT_FOUND, "secrets.read.owner"),
    ),
    (
        "read_missing",
        lambda: can_read_secret(FINDER, None),
        Deny(U.NOT_FOUND, "secrets.read.owner"),
    ),
    # write
    ("write_owner", lambda: can_write_secret(FINDER, ITEM, SECRET), ALLOW),
    (
        "write_signed_out",
        lambda: can_write_secret(ANONYMOUS, ITEM, SECRET),
        Deny(U.UNAUTHENTICATED, "secrets.write.signed_in"),
    ),
    (
        "write_without_item",
        lambda: can_write_secret(FINDER, None, SECRET),
        Deny(U.NOT_FOUND, "secrets.write.item_exists"),
    ),
    (
        "write_attacker_spoofing_owner",
        lambda: can_write_secret(ATTACKER, ITEM, secret(owner_uid=ATTACKER_UID)),
        Deny(U.NOT_FOUND, "secrets.write.item_owner"),
    ),
    (
        "write_claimant",
        lambda: can_write_secret(CLAIMANT, ITEM, SECRET),
        Deny(U.NOT_FOUND, "secrets.write.item_owner"),
    ),
    (
        "write_for_other_item",
        lambda: can_write_secret(FINDER, ITEM, secret(item_id="found2")),
        Deny(U.INVALID_REQUEST, "secrets.write.item_id_matches"),
    ),
    (
        "write_with_other_owner",
        lambda: can_write_secret(FINDER, ITEM, replace(SECRET, owner_uid=ATTACKER_UID)),
        Deny(U.FORBIDDEN, "secrets.write.owner_is_caller"),
    ),
    # delete
    ("delete_owner", lambda: can_delete_secret(FINDER, SECRET), ALLOW),
    (
        "delete_signed_out",
        lambda: can_delete_secret(ANONYMOUS, SECRET),
        Deny(U.UNAUTHENTICATED, "secrets.delete.signed_in"),
    ),
    (
        "delete_attacker",
        lambda: can_delete_secret(ATTACKER, SECRET),
        Deny(U.NOT_FOUND, "secrets.delete.owner"),
    ),
    (
        "delete_missing",
        lambda: can_delete_secret(FINDER, None),
        Deny(U.NOT_FOUND, "secrets.delete.owner"),
    ),
]


@pytest.mark.parametrize(("check", "expected"), [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_secret_policy(check: Callable[[], Decision], expected: Decision) -> None:
    assert check() == expected


def test_a_secret_is_never_revealed_to_non_owners() -> None:
    """Every non-owner gets the same answer as for a missing secret (section 5.7)."""
    missing = can_read_secret(CLAIMANT, None)
    assert can_read_secret(CLAIMANT, SECRET) == missing
    assert can_read_secret(ATTACKER, SECRET) == missing
