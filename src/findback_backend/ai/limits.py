"""Limits on AI calls: time, concurrency and the daily cloud cap.

All of them live in memory, per process (architecture section 7.3): a restart resets
them, and several workers would each have their own.
"""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Final

from findback_backend.ai.privacy_guard import PrivacyViolation
from findback_backend.ai.providers.base import (
    AI_TIMEOUT_SECONDS,
    AIBusyError,
    AIUnavailableError,
)
from findback_backend.domain.clock import Clock

MAX_AI_CALLS: Final = 4
_DAY_MS: Final = 24 * 60 * 60 * 1000


class AICallPool:
    """Runs provider calls in worker threads: at most ``max_calls`` at once, never queued.

    A call that times out is abandoned, but keeps its slot until it really ends, so the
    limit also holds for calls nobody waits for any more.
    """

    def __init__(
        self, max_calls: int = MAX_AI_CALLS, timeout_seconds: float = AI_TIMEOUT_SECONDS
    ) -> None:
        self._timeout = timeout_seconds
        self._slots = threading.BoundedSemaphore(max_calls)
        self._executor = ThreadPoolExecutor(max_calls, thread_name_prefix="ai-call")

    def run[T](self, call: Callable[[], T]) -> T:
        """The call's result. Any failure but ``PrivacyViolation`` is ``AIUnavailableError``."""
        if not self._slots.acquire(blocking=False):
            raise AIBusyError
        try:
            future = self._executor.submit(call)
        except RuntimeError:  # the app is shutting down
            self._slots.release()
            raise AIUnavailableError("closed") from None
        future.add_done_callback(lambda _: self._slots.release())
        try:
            return future.result(self._timeout)
        except (AIUnavailableError, PrivacyViolation):
            raise
        except TimeoutError:
            raise AIUnavailableError("timeout") from None
        except Exception as exc:
            # Only the type: a provider's message could quote the prompt or a key.
            raise AIUnavailableError(type(exc).__name__) from None

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


class DailyCap:
    """At most ``limit`` cloud calls per UTC day, for all users together.

    A call counts when it starts, whether it succeeds or not.
    """

    def __init__(self, limit: int, clock: Clock) -> None:
        self._limit = limit
        self._clock = clock
        self._lock = threading.Lock()
        self._day = 0
        self._used = 0

    def reached(self) -> bool:
        """Whether today's allowance is used up (nothing is counted)."""
        with self._lock:
            today = self._clock.now_ms() // _DAY_MS <= self._day
            return self._limit <= 0 or (today and self._used >= self._limit)

    def take(self) -> bool:
        with self._lock:
            day = self._clock.now_ms() // _DAY_MS
            if day > self._day:  # a clock set back never gives calls back
                self._day, self._used = day, 0
            if self._used >= self._limit:
                return False
            self._used += 1
            return True
