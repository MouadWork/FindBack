"""Server clock (architecture C14: the server sets every timestamp).

Timestamps are integer milliseconds since the Unix epoch, as in the original.
"""

import time
from typing import Protocol


class Clock(Protocol):
    def now_ms(self) -> int: ...


class SystemClock:
    """Wall-clock time in milliseconds."""

    def now_ms(self) -> int:
        return time.time_ns() // 1_000_000


class MonotonicClock(Protocol):
    """Elapsed-time source: never jumps when the wall clock is adjusted.

    Its values mean nothing on their own; only differences between two readings in
    the same process do. Never stored: persisted timestamps come from ``Clock``.
    """

    def monotonic_ms(self) -> int: ...


class SystemMonotonicClock:
    """``time.monotonic_ns`` in milliseconds."""

    def monotonic_ms(self) -> int:
        return time.monotonic_ns() // 1_000_000
