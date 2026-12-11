"""Allow/deny table for item policies (original ``match /items/{itemId}``)."""

from collections.abc import Callable
from dataclasses import replace

import pytest

from findback_backend.policies.decision import ALLOW, Decision, Deny, DenyReason
from findback_backend.policies.items import (
    can_create_item,
    can_delete_item,
    can_list_own_items,
    can_read_item,
    can_update_item,
)
from findback_contracts.enums import ItemStatus, ItemType
from tests.backend.unit.policies._samples import (
    ANONYMOUS,
    ATTACKER,
    ATTACKER_UID,
    CLAIMANT,
    FINDER,
    NOW,
    found_item,
)

ITEM = found_item()
RETURNED = replace(ITEM, status=ItemStatus.RETURNED)
U = DenyReason

CASES: list[tuple[str, Callable[[], Decision], Decision]] = [
    # read: public
    ("read_signed_out", lambda: can_read_item(ANONYMOUS, ITEM), ALLOW),
    ("read_other_user", lambda: can_read_item(ATTACKER, ITEM), ALLOW),
    ("read_missing", lambda: can_read_item(FINDER, None), Deny(U.NOT_FOUND, "items.read.exists")),
    # list own
    ("list_own", lambda: can_list_own_items(FINDER), ALLOW),
    (
        "list_own_signed_out",
        lambda: can_list_own_items(ANONYMOUS),
        Deny(U.UNAUTHENTICATED, "items.list_own.signed_in"),
    ),
    # create
    ("create_owner", lambda: can_create_item(FINDER, ITEM), ALLOW),
    (
        "create_signed_out",
        lambda: can_create_item(ANONYMOUS, ITEM),
        Deny(U.UNAUTHENTICATED, "items.create.signed_in"),
    ),
    (
        "create_for_someone_else",
        lambda: can_create_item(ATTACKER, ITEM),
        Deny(U.FORBIDDEN, "items.create.owner_is_caller"),
    ),
    (
        "create_already_returned",
        lambda: can_create_item(FINDER, RETURNED),
        Deny(U.INVALID_REQUEST, "items.create.status_active"),
    ),
    # update
    (
        "update_title",
        lambda: can_update_item(FINDER, ITEM, replace(ITEM, title="Black Sony Earbuds Case")),
        ALLOW,
    ),
    (
        "update_active_to_returned",
        lambda: can_update_item(FINDER, ITEM, RETURNED),
        ALLOW,
    ),
    (
        "update_returned_item_stays_returned",
        lambda: can_update_item(FINDER, RETURNED, replace(RETURNED, title="New title")),
        ALLOW,
    ),
    (
        "update_signed_out",
        lambda: can_update_item(ANONYMOUS, ITEM, ITEM),
        Deny(U.UNAUTHENTICATED, "items.update.signed_in"),
    ),
    (
        "update_missing",
        lambda: can_update_item(FINDER, None, ITEM),
        Deny(U.NOT_FOUND, "items.update.exists"),
    ),
    (
        "update_by_attacker",
        lambda: can_update_item(ATTACKER, ITEM, replace(ITEM, title="Hacked title")),
        Deny(U.FORBIDDEN, "items.update.owner"),
    ),
    (
        "update_by_claimant",
        lambda: can_update_item(CLAIMANT, ITEM, ITEM),
        Deny(U.FORBIDDEN, "items.update.owner"),
    ),
    (
        "update_other_document",
        lambda: can_update_item(FINDER, ITEM, replace(ITEM, id="found9")),
        Deny(U.INVALID_REQUEST, "items.update.same_document"),
    ),
    (
        "update_type",
        lambda: can_update_item(FINDER, ITEM, replace(ITEM, type=ItemType.LOST)),
        Deny(U.FORBIDDEN, "items.update.immutable_fields"),
    ),
    (
        "update_owner",
        lambda: can_update_item(FINDER, ITEM, replace(ITEM, owner_uid=ATTACKER_UID)),
        Deny(U.FORBIDDEN, "items.update.immutable_fields"),
    ),
    (
        "update_created_at",
        lambda: can_update_item(FINDER, ITEM, replace(ITEM, created_at=NOW + 1)),
        Deny(U.FORBIDDEN, "items.update.immutable_fields"),
    ),
    (
        "update_returned_back_to_active",
        lambda: can_update_item(FINDER, RETURNED, ITEM),
        Deny(U.INVALID_STATE, "items.update.returned_is_final"),
    ),
    # delete
    ("delete_owner", lambda: can_delete_item(FINDER, ITEM), ALLOW),
    (
        "delete_signed_out",
        lambda: can_delete_item(ANONYMOUS, ITEM),
        Deny(U.UNAUTHENTICATED, "items.delete.signed_in"),
    ),
    (
        "delete_missing",
        lambda: can_delete_item(FINDER, None),
        Deny(U.NOT_FOUND, "items.delete.exists"),
    ),
    (
        "delete_by_attacker",
        lambda: can_delete_item(ATTACKER, ITEM),
        Deny(U.FORBIDDEN, "items.delete.owner"),
    ),
]


@pytest.mark.parametrize(("check", "expected"), [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_item_policy(check: Callable[[], Decision], expected: Decision) -> None:
    assert check() == expected
