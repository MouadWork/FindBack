"""Timeouts, call slots and the daily cloud cap (ai/limits.py)."""

import threading
import time

import pytest

from findback_backend.ai.limits import MAX_AI_CALLS, AICallPool, DailyCap
from findback_backend.ai.providers.base import (
    AI_TIMEOUT_SECONDS,
    AIBusyError,
    AIUnavailableError,
)
from tests.fakes.ai import Gate
from tests.fakes.clock import FakeClock

DAY_MS = 24 * 60 * 60 * 1000


def wait_until_free(pool: AICallPool) -> str:
    """A call after the slot is given back (that happens in the worker thread)."""
    deadline = time.monotonic() + 5
    while True:
        try:
            return pool.run(lambda: "free")
        except AIBusyError:
            assert time.monotonic() < deadline
            time.sleep(0.005)


def test_the_approved_limits() -> None:
    assert (MAX_AI_CALLS, AI_TIMEOUT_SECONDS) == (4, 25.0)
    assert AICallPool()._timeout == 25.0


def test_a_slow_call_times_out_and_keeps_its_slot_until_it_ends() -> None:
    gate = Gate()
    pool = AICallPool(max_calls=1, timeout_seconds=0.05)
    with pytest.raises(AIUnavailableError, match="timeout"):
        pool.run(gate)
    with pytest.raises(AIBusyError):
        pool.run(gate)
    gate.open.set()
    assert wait_until_free(pool) == "free"


def test_at_most_four_calls_run_and_the_next_is_refused_at_once() -> None:
    gate = Gate()
    pool = AICallPool()
    results: list[str] = []
    threads = [
        threading.Thread(target=lambda: results.append(pool.run(gate))) for _ in range(MAX_AI_CALLS)
    ]
    for thread in threads:
        thread.start()
    for _ in threads:
        assert gate.started.acquire(timeout=5)
    started = time.monotonic()
    with pytest.raises(AIBusyError, match="busy"):
        pool.run(gate)
    assert time.monotonic() - started < 1
    gate.open.set()
    for thread in threads:
        thread.join(5)
    assert results == ["{}"] * MAX_AI_CALLS
    assert wait_until_free(pool) == "free"


def test_failed_calls_give_their_slot_back() -> None:
    pool = AICallPool(max_calls=1)

    def fail() -> str:
        raise ValueError("detail")

    for _ in range(3):
        with pytest.raises(AIUnavailableError, match=r"^ValueError$"):
            pool.run(fail)
        wait_until_free(pool)


def test_a_closed_pool_is_unavailable() -> None:
    pool = AICallPool(max_calls=1)
    pool.close()
    for _ in range(2):  # the slot is given back each time
        with pytest.raises(AIUnavailableError, match="closed"):
            pool.run(lambda: "x")


def test_the_daily_cap_resets_at_the_next_utc_day_only() -> None:
    clock = FakeClock(start_ms=20_000 * DAY_MS)
    cap = DailyCap(2, clock)
    assert [cap.take() for _ in range(3)] == [True, True, False]
    clock.advance(DAY_MS - 1)
    assert not cap.take()
    clock.advance(1)
    assert cap.take()
    clock._now_ms -= DAY_MS  # the server clock is set back
    assert [cap.take(), cap.take()] == [True, False]


def test_a_cap_of_zero_allows_nothing() -> None:
    assert not DailyCap(0, FakeClock()).take()


def test_the_daily_cap_is_exact_under_parallel_use() -> None:
    cap = DailyCap(50, FakeClock())
    taken: list[bool] = []
    threads = [
        threading.Thread(target=lambda: taken.extend(cap.take() for _ in range(25)))
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum(taken) == 50
