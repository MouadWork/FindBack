"""The 6 original security rules tests, replayed against the policies.

Each original ``assertSucceeds`` becomes ``assert decision`` and each ``assertFails``
becomes ``assert not decision``. The same scenarios run again over HTTP with three
real users in Phase 5 (architecture section 9).
"""

from dataclasses import replace

from findback_backend.policies.chats import (
    ItemReturnStep,
    can_open_chat,
    can_update_chat,
    can_view_chat,
    item_return_step,
)
from findback_backend.policies.claims import can_create_claim, can_decide_claim, can_view_claim
from findback_backend.policies.items import (
    can_create_item,
    can_delete_item,
    can_read_item,
    can_update_item,
)
from findback_backend.policies.messages import can_read_messages, can_send_message
from findback_backend.policies.reports import (
    can_change_report,
    can_create_report,
    can_read_report,
)
from findback_backend.policies.secrets import can_read_secret, can_write_secret
from findback_contracts.enums import ChatStatus, ClaimStatus, ItemStatus, ItemType
from tests.backend.unit.policies._samples import (
    ANONYMOUS,
    ATTACKER,
    ATTACKER_UID,
    CLAIMANT,
    CLAIMANT_UID,
    FINDER,
    FINDER_UID,
    NOW,
    chat,
    claim,
    found_item,
    lost_item,
    message,
    report,
    secret,
)


def test_rules_original_blocks_unauthenticated_creation_and_allows_owner_crud() -> None:
    """Ported from tests/firestore.rules.test.ts: FindBack Firestore Security Rules >
    blocks unauthenticated item creation and allows owner CRUD."""
    item = found_item("item1")
    assert not can_create_item(ANONYMOUS, item)
    assert can_create_item(FINDER, item)
    assert can_read_item(ANONYMOUS, item)  # public read without auth

    assert not can_update_item(ATTACKER, item, replace(item, title="Hacked title"))
    assert not can_delete_item(ATTACKER, item)

    assert not can_update_item(FINDER, item, replace(item, type=ItemType.LOST))
    assert not can_update_item(FINDER, item, replace(item, owner_uid=ATTACKER_UID))

    edited = replace(item, title="Black Sony Earbuds Case", updated_at=1_764_370_005_000)
    assert can_update_item(FINDER, item, edited)


def test_rules_original_protects_item_secrets_for_the_owner_only() -> None:
    """Ported from tests/firestore.rules.test.ts: FindBack Firestore Security Rules >
    protects itemSecrets strictly for the item owner."""
    item = found_item("item1")
    stored = secret("item1")
    assert can_write_secret(FINDER, item, stored)
    assert can_read_secret(FINDER, stored)

    assert not can_read_secret(CLAIMANT, stored)
    assert not can_read_secret(ATTACKER, stored)
    spoofed = replace(stored, owner_uid=ATTACKER_UID, expected_details="Spoofed")
    assert not can_write_secret(ATTACKER, item, spoofed)


def test_rules_original_enforces_claim_rules() -> None:
    """Ported from tests/firestore.rules.test.ts: FindBack Firestore Security Rules >
    enforces claims rules: found items only, no self-claim, no forged finderUid,
    finder-only decision."""
    found1 = found_item("found1", FINDER_UID)
    lost1 = lost_item("lost1", CLAIMANT_UID)
    valid = claim(found1)

    # Cannot claim a LOST item
    assert not can_create_claim(FINDER, lost1, claim(lost1, claimant_uid=FINDER_UID), None)
    # Finder cannot claim their own found item
    assert not can_create_claim(FINDER, found1, claim(found1, claimant_uid=FINDER_UID), None)
    # Claimant cannot forge finderUid or pre-set status to accepted
    assert not can_create_claim(CLAIMANT, found1, replace(valid, finder_uid=ATTACKER_UID), None)
    assert not can_create_claim(CLAIMANT, found1, replace(valid, status=ClaimStatus.ACCEPTED), None)
    # Valid claim succeeds
    assert can_create_claim(CLAIMANT, found1, valid, None)
    # Third user cannot read the claim
    assert not can_view_claim(ATTACKER, valid)

    accepted = replace(valid, status=ClaimStatus.ACCEPTED, updated_at=1_764_370_002_000)
    # Claimant cannot accept their own claim; attacker cannot decide it
    assert not can_decide_claim(CLAIMANT, valid, accepted)
    assert not can_decide_claim(ATTACKER, valid, accepted)

    # Finder accepts the claim and opens the chat in one write
    accepted = replace(accepted, updated_at=1_764_370_003_000)
    assert can_decide_claim(FINDER, valid, accepted)
    assert can_open_chat(FINDER, accepted, chat(accepted), None)


def test_rules_original_restricts_messages_to_participants() -> None:
    """Ported from tests/firestore.rules.test.ts: FindBack Firestore Security Rules >
    restricts chat messages to participants and stops writes when blocked or closed."""
    open_chat = chat(claim(found_item(), status=ClaimStatus.ACCEPTED))

    # Participants can write; a third user can't read or write
    assert can_send_message(CLAIMANT, open_chat, message(CLAIMANT_UID))
    assert not can_view_chat(ATTACKER, open_chat)
    assert not can_read_messages(ATTACKER, open_chat)
    assert not can_send_message(ATTACKER, open_chat, message(ATTACKER_UID, "Intruder message"))

    # Sender spoofing blocked
    assert not can_send_message(CLAIMANT, open_chat, message(FINDER_UID, "Spoofed sender"))

    # Blocking the chat stops all future messages
    blocked = replace(
        open_chat, status=ChatStatus.BLOCKED, blocked_by=CLAIMANT_UID, updated_at=NOW + 4000
    )
    assert can_update_chat(CLAIMANT, open_chat, blocked)
    assert not can_send_message(FINDER, blocked, message(FINDER_UID, "Message after block"))


def test_rules_original_returned_items_and_closed_chats_are_final() -> None:
    """Ported from tests/firestore.rules.test.ts: FindBack Firestore Security Rules >
    prevents reverting returned items to active and blocks messages on closed chats."""
    found2 = found_item("found2", FINDER_UID)
    open_chat = chat(claim(found2, status=ClaimStatus.ACCEPTED))

    # Finder closes the chat and marks the item returned
    closed = replace(open_chat, status=ChatStatus.CLOSED, updated_at=1_764_370_002_000)
    assert can_update_chat(FINDER, open_chat, closed)
    assert item_return_step(FINDER, open_chat, found2) is ItemReturnStep.MARK_RETURNED
    returned = replace(found2, status=ItemStatus.RETURNED, updated_at=1_764_370_002_000)
    assert can_update_item(FINDER, found2, returned)

    # A returned item cannot be reverted to active
    assert not can_update_item(
        FINDER, returned, replace(returned, status=ItemStatus.ACTIVE, updated_at=1_764_370_003_000)
    )

    # A closed chat rejects messages from both participants
    assert not can_send_message(CLAIMANT, closed, message(CLAIMANT_UID, "Hello after close"))
    assert not can_send_message(FINDER, closed, message(FINDER_UID, "Reply after close"))


def test_rules_original_reports_are_create_only() -> None:
    """Ported from tests/firestore.rules.test.ts: FindBack Firestore Security Rules >
    allows create-only reports for signed-in users and denies reads/updates."""
    assert not can_create_report(ANONYMOUS, report("anon"))

    stored = report(CLAIMANT_UID)
    assert can_create_report(CLAIMANT, stored)
    assert not can_read_report(CLAIMANT, stored)
    assert not can_change_report(CLAIMANT, stored)  # one policy covers update and delete
