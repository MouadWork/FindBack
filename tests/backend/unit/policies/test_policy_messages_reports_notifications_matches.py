"""Allow/deny tables for messages, reports, notifications, matching and the account."""

from collections.abc import Callable
from dataclasses import replace

import pytest

from findback_backend.policies.account import can_delete_account, can_export_account
from findback_backend.policies.decision import ALLOW, Decision, Deny, DenyReason
from findback_backend.policies.matches import can_request_matches, is_match_candidate
from findback_backend.policies.messages import (
    can_change_message,
    can_read_messages,
    can_send_message,
)
from findback_backend.policies.notifications import (
    can_list_notifications,
    can_mark_notification_read,
)
from findback_backend.policies.reports import (
    can_change_report,
    can_create_report,
    can_read_report,
)
from findback_contracts.enums import ChatStatus, ItemStatus
from tests.backend.unit.policies._samples import (
    ANONYMOUS,
    ATTACKER,
    ATTACKER_UID,
    CLAIMANT,
    CLAIMANT_UID,
    FINDER,
    FINDER_UID,
    chat,
    found_item,
    lost_item,
    message,
    notification,
    report,
)

CHAT = chat()
BLOCKED = replace(CHAT, status=ChatStatus.BLOCKED, blocked_by=CLAIMANT_UID)
CLOSED = replace(CHAT, status=ChatStatus.CLOSED)
REPORT = report()
NOTIFICATION = notification()
U = DenyReason

CASES: list[tuple[str, Callable[[], Decision], Decision]] = [
    # messages: read
    ("messages_read_finder", lambda: can_read_messages(FINDER, CHAT), ALLOW),
    ("messages_read_claimant", lambda: can_read_messages(CLAIMANT, CHAT), ALLOW),
    ("messages_read_blocked_chat", lambda: can_read_messages(CLAIMANT, BLOCKED), ALLOW),
    (
        "messages_read_signed_out",
        lambda: can_read_messages(ANONYMOUS, CHAT),
        Deny(U.UNAUTHENTICATED, "messages.read.signed_in"),
    ),
    (
        "messages_read_attacker",
        lambda: can_read_messages(ATTACKER, CHAT),
        Deny(U.NOT_FOUND, "messages.read.participant"),
    ),
    (
        "messages_read_missing_chat",
        lambda: can_read_messages(FINDER, None),
        Deny(U.NOT_FOUND, "messages.read.participant"),
    ),
    # messages: send
    ("send_claimant", lambda: can_send_message(CLAIMANT, CHAT, message(CLAIMANT_UID)), ALLOW),
    ("send_finder", lambda: can_send_message(FINDER, CHAT, message(FINDER_UID)), ALLOW),
    (
        "send_signed_out",
        lambda: can_send_message(ANONYMOUS, CHAT, message()),
        Deny(U.UNAUTHENTICATED, "messages.create.signed_in"),
    ),
    (
        "send_attacker",
        lambda: can_send_message(ATTACKER, CHAT, message(ATTACKER_UID)),
        Deny(U.NOT_FOUND, "messages.create.participant"),
    ),
    (
        "send_missing_chat",
        lambda: can_send_message(FINDER, None, message(FINDER_UID)),
        Deny(U.NOT_FOUND, "messages.create.participant"),
    ),
    (
        "send_spoofed_sender",
        lambda: can_send_message(CLAIMANT, CHAT, message(FINDER_UID)),
        Deny(U.FORBIDDEN, "messages.create.sender_is_caller"),
    ),
    (
        "send_to_blocked_chat",
        lambda: can_send_message(FINDER, BLOCKED, message(FINDER_UID)),
        Deny(U.INVALID_STATE, "messages.create.chat_open"),
    ),
    (
        "send_to_closed_chat_claimant",
        lambda: can_send_message(CLAIMANT, CLOSED, message(CLAIMANT_UID)),
        Deny(U.INVALID_STATE, "messages.create.chat_open"),
    ),
    (
        "send_to_closed_chat_finder",
        lambda: can_send_message(FINDER, CLOSED, message(FINDER_UID)),
        Deny(U.INVALID_STATE, "messages.create.chat_open"),
    ),
    # messages: never changed
    (
        "message_change_by_sender",
        lambda: can_change_message(CLAIMANT, message(CLAIMANT_UID)),
        Deny(U.FORBIDDEN, "messages.change.never"),
    ),
    # reports
    ("report_create", lambda: can_create_report(CLAIMANT, REPORT), ALLOW),
    (
        "report_create_signed_out",
        lambda: can_create_report(ANONYMOUS, report("anon")),
        Deny(U.UNAUTHENTICATED, "reports.create.signed_in"),
    ),
    (
        "report_in_someone_elses_name",
        lambda: can_create_report(ATTACKER, REPORT),
        Deny(U.FORBIDDEN, "reports.create.reporter_is_caller"),
    ),
    (
        "report_read_by_reporter",
        lambda: can_read_report(CLAIMANT, REPORT),
        Deny(U.FORBIDDEN, "reports.read.never"),
    ),
    (
        "report_change_by_reporter",
        lambda: can_change_report(CLAIMANT, REPORT),
        Deny(U.FORBIDDEN, "reports.change.never"),
    ),
    # notifications
    ("notifications_list", lambda: can_list_notifications(FINDER), ALLOW),
    (
        "notifications_list_signed_out",
        lambda: can_list_notifications(ANONYMOUS),
        Deny(U.UNAUTHENTICATED, "notifications.list.signed_in"),
    ),
    ("notification_mark_read", lambda: can_mark_notification_read(FINDER, NOTIFICATION), ALLOW),
    (
        "notification_mark_read_signed_out",
        lambda: can_mark_notification_read(ANONYMOUS, NOTIFICATION),
        Deny(U.UNAUTHENTICATED, "notifications.mark_read.signed_in"),
    ),
    (
        "notification_mark_read_by_other_user",
        lambda: can_mark_notification_read(CLAIMANT, NOTIFICATION),
        Deny(U.NOT_FOUND, "notifications.mark_read.recipient"),
    ),
    (
        "notification_mark_read_missing",
        lambda: can_mark_notification_read(FINDER, None),
        Deny(U.NOT_FOUND, "notifications.mark_read.recipient"),
    ),
    # matching: public (A2)
    ("matches_signed_out", lambda: can_request_matches(ANONYMOUS, found_item()), ALLOW),
    ("matches_any_user", lambda: can_request_matches(ATTACKER, found_item()), ALLOW),
    (
        "matches_missing_source",
        lambda: can_request_matches(ANONYMOUS, None),
        Deny(U.NOT_FOUND, "matches.request.source_exists"),
    ),
    # account (AD1): own account only, and only signed in
    ("account_export", lambda: can_export_account(FINDER), ALLOW),
    (
        "account_export_signed_out",
        lambda: can_export_account(ANONYMOUS),
        Deny(U.UNAUTHENTICATED, "account.export.signed_in"),
    ),
    ("account_delete", lambda: can_delete_account(FINDER), ALLOW),
    (
        "account_delete_signed_out",
        lambda: can_delete_account(ANONYMOUS),
        Deny(U.UNAUTHENTICATED, "account.delete.signed_in"),
    ),
]


@pytest.mark.parametrize(("check", "expected"), [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_policy(check: Callable[[], Decision], expected: Decision) -> None:
    assert check() == expected


def test_match_candidates_are_active_items_of_the_opposite_type() -> None:
    source = found_item()
    assert is_match_candidate(source, lost_item())
    assert not is_match_candidate(source, found_item("found2"))
    assert not is_match_candidate(source, replace(lost_item(), status=ItemStatus.RETURNED))
    assert not is_match_candidate(source, replace(lost_item(), id=source.id))
