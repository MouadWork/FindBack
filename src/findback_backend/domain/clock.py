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
