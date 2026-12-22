"""The message cursor ``"<createdAt>:<messageId>"`` (audit M3) and document positions."""

import time
from typing import Any

import pytest

from findback_backend.domain.clock import SystemMonotonicClock
from findback_backend.domain.models import ChatMessage
from findback_backend.repositories.messages import CREATED_AT_MAX, MessageCursor, position_of


def test_round_trip() -> None:
    cursor = MessageCursor(1_764_370_000_123, "aB3dE5gH7jK9mN1pQ3sT")
    assert cursor.encode() == "1764370000123:aB3dE5gH7jK9mN1pQ3sT"
    assert MessageCursor.decode(cursor.encode()) == cursor


def test_of_message() -> None:
    message = ChatMessage("m1", "user_a", "Hi", 42)
    assert MessageCursor.of(message) == MessageCursor(42, "m1")
    assert MessageCursor.decode("0:m1") == MessageCursor(0, "m1")


def test_message_id_may_contain_the_separator() -> None:
    # Only the first ":" separates; document IDs may contain ":" themselves.
    assert MessageCursor.decode("5:a:b") == MessageCursor(5, "a:b")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "123",
        ":abc",
        "123:",
        "-1:abc",
        "+1:abc",
        "01:abc",
        "1.5:abc",
        " 1:abc",
        "12345678901234567:abc",
        "1:a/b",
        "1:__x__",
        "1:.",
    ],
)
def test_invalid_cursors_are_refused(text: str) -> None:
    assert MessageCursor.decode(text) is None


def test_query_fields_follow_the_message_order() -> None:
    assert MessageCursor(7, "m9").fields() == {"createdAt": 7, "__name__": "m9"}


def test_largest_created_at_round_trips() -> None:
    cursor = MessageCursor(CREATED_AT_MAX, "m")
    assert MessageCursor.decode(cursor.encode()) == cursor


class _Snapshot:
    def __init__(self, doc_id: str, data: dict[str, Any] | None) -> None:
        self.id = doc_id
        self._data = data

    def to_dict(self) -> dict[str, Any] | None:
        return self._data


@pytest.mark.parametrize(
    ("created_at", "expected"),
    [
        (0, MessageCursor(0, "d")),
        (1_700_000_000_123, MessageCursor(1_700_000_000_123, "d")),
        (3000.0, MessageCursor(3000, "d")),  # a whole float still has a position
        (CREATED_AT_MAX, MessageCursor(CREATED_AT_MAX, "d")),
    ],
)
def test_position_of_nameable_documents(created_at: float, expected: MessageCursor) -> None:
    snapshot = _Snapshot("d", {"createdAt": created_at, "text": "unreadable or not"})
    assert position_of(snapshot) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        {"createdAt": None},
        {"createdAt": True},
        {"createdAt": "1000"},
        {"createdAt": 1500.5},
        {"createdAt": -1},
        {"createdAt": CREATED_AT_MAX + 1},
        {"createdAt": float("inf")},
        {"createdAt": float("nan")},
    ],
)
def test_position_of_unnameable_documents(data: dict[str, Any] | None) -> None:
    assert position_of(_Snapshot("d", data)) is None  # type: ignore[arg-type]


def test_position_of_refuses_an_id_no_cursor_can_carry() -> None:
    assert position_of(_Snapshot("__x__", {"createdAt": 5})) is None  # type: ignore[arg-type]


def test_system_monotonic_clock_uses_monotonic_time(monkeypatch: pytest.MonkeyPatch) -> None:
    readings = iter([5_000_000, 5_999_999, 7_000_000])
    monkeypatch.setattr(time, "monotonic_ns", lambda: next(readings))
    monkeypatch.setattr(time, "time_ns", lambda: pytest.fail("wall clock used"))
    clock = SystemMonotonicClock()
    assert [clock.monotonic_ms() for _ in range(3)] == [5, 5, 7]
