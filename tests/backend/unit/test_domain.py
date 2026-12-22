"""Domain helpers: actor and display names, deterministic IDs, clocks."""

import time

import pytest

from findback_backend.domain.actor import DEFAULT_DISPLAY_NAME, Actor, sanitize_display_name
from findback_backend.domain.clock import Clock, SystemClock
from findback_backend.domain.ids import (
    chat_blocked_notification_id,
    chat_id,
    claim_id,
    claim_notification_id,
    item_returned_notification_id,
    new_message_notification_id,
)
from findback_contracts.enums import NotificationType
from tests.fakes.clock import FakeClock

# --- Display names (ported sanitizeOwnerDisplayName) -------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, DEFAULT_DISPLAY_NAME),
        ("", DEFAULT_DISPLAY_NAME),
        ("   ", DEFAULT_DISPLAY_NAME),
        ("  Amine  ", "Amine"),
        ("amine@student.edu", "amine"),
        ("Amine <amine@student.edu>", "Amine <amine"),
        ("@student.edu", DEFAULT_DISPLAY_NAME),
        ("a" * 100, "a" * 80),
        ("b" * 100 + "@x.y", "b" * 80),
    ],
)
def test_sanitize_display_name(raw: str | None, expected: str) -> None:
    assert sanitize_display_name(raw) == expected


@pytest.mark.parametrize("raw", ["x@y.z", "Name a@b.c", "@", "a@b@c", " me@mail.com "])
def test_sanitized_names_never_contain_an_email_address(raw: str) -> None:
    assert "@" not in sanitize_display_name(raw)


def test_actor_create_cleans_the_name() -> None:
    actor = Actor.create("uid1", "amine@student.edu")
    assert (actor.uid, actor.display_name) == ("uid1", "amine")


@pytest.mark.parametrize(
    ("uid", "name"), [("uid1", "a@b.c"), ("uid1", ""), ("uid1", " Amine"), ("", "Amine")]
)
def test_actor_refuses_unclean_values(uid: str, name: str) -> None:
    with pytest.raises(ValueError, match=r"uid|sanitized"):
        Actor(uid=uid, display_name=name)


# --- Deterministic IDs ----------------------------------------------------------------------


def test_claim_and_chat_ids() -> None:
    assert claim_id("item1", "uid2") == "item1_uid2"
    assert chat_id("item1_uid2") == "item1_uid2"


def test_notification_ids_follow_section_7_5() -> None:
    assert claim_notification_id(NotificationType.CLAIM_RECEIVED, "c1") == "claim_received__c1"
    assert claim_notification_id(NotificationType.CLAIM_ACCEPTED, "c1") == "claim_decided__c1"
    assert claim_notification_id(NotificationType.CLAIM_REJECTED, "c1") == "claim_decided__c1"
    assert new_message_notification_id("c1", "u1") == "new_message__c1__u1"
    assert chat_blocked_notification_id("c1", "u1") == "chat_blocked__c1__u1"
    assert item_returned_notification_id("c1") == "item_returned__c1"


@pytest.mark.parametrize(
    "kind",
    [NotificationType.NEW_MESSAGE, NotificationType.CHAT_BLOCKED, NotificationType.ITEM_RETURNED],
)
def test_claim_notification_id_refuses_other_kinds(kind: NotificationType) -> None:
    with pytest.raises(ValueError, match="not a claim notification"):
        claim_notification_id(kind, "c1")


@pytest.mark.parametrize("bad", ["", "a/b", "/"])
def test_ids_refuse_empty_parts_and_slashes(bad: str) -> None:
    with pytest.raises(ValueError, match="without '/'"):
        claim_id(bad, "uid")
    with pytest.raises(ValueError, match="without '/'"):
        claim_id("item", bad)
    with pytest.raises(ValueError, match="without '/'"):
        new_message_notification_id("c1", bad)


# --- Clocks ---------------------------------------------------------------------------------


def test_system_clock_returns_integer_milliseconds() -> None:
    clock: Clock = SystemClock()
    before = time.time_ns() // 1_000_000
    now = clock.now_ms()
    after = time.time_ns() // 1_000_000
    assert isinstance(now, int)
    assert before <= now <= after


def test_fake_clock_moves_only_forward_on_request() -> None:
    clock: Clock = FakeClock(start_ms=1000)
    assert clock.now_ms() == 1000
    fake = FakeClock(start_ms=1000)
    fake.advance(250)
    assert fake.now_ms() == 1250
    with pytest.raises(ValueError, match="backwards"):
        fake.advance(-1)
