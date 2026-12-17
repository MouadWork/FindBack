"""Rate limits for the AI endpoints (architecture section 7.3, decision A2) and for writes.

A signed-in caller has ``USER_LIMIT`` AI requests per minute, all AI endpoints together.
A signed-out caller has ``ADDRESS_LIMIT`` per network address. The address is the direct
peer of the connection; ``X-Forwarded-For`` and similar headers are never read, because
anyone can send them. Behind a proxy or the Streamlit server, signed-out users therefore
share one limit. Counts live in this process only and are lost on restart.

Writes (items, claims, messages, chat actions, reports and photo redaction) have their own
limit of ``WRITE_LIMIT`` a minute per signed-in user (security checklist RL-5). It is a
brake on scripted flooding, far above what a person can do by hand; retries of the same
idempotent request count too.

Uvicorn rewrites the peer address from those headers for local proxies by default: run it
with ``--no-proxy-headers``.
"""

import ipaddress
import math
import threading
from collections import deque
from typing import Annotated, Final

from fastapi import Depends, Request
from fastapi.params import Depends as DependsParam

from findback_backend.api.actor import authenticate, optional_actor
from findback_backend.api.errors import RATE_LIMITED, ApiError
from findback_backend.domain.clock import MonotonicClock, SystemMonotonicClock

USER_LIMIT: Final = 10
ADDRESS_LIMIT: Final = 5
WRITE_LIMIT: Final = 60
WINDOW_MS: Final = 60_000
MAX_KEYS: Final = 10_000
_IPV6_NETWORK_BITS: Final = 64  # one customer can use a whole /64


class RateLimiter:
    """At most ``limit`` accepted requests per key in any ``WINDOW_MS``.

    Refused requests do not count. At most ``max_keys`` keys are remembered: when all are
    in use, new keys are refused rather than let in uncounted.
    """

    def __init__(
        self, limit: int, clock: MonotonicClock | None = None, max_keys: int = MAX_KEYS
    ) -> None:
        self._limit = limit
        self._clock = clock or SystemMonotonicClock()
        self._max_keys = max_keys
        self._lock = threading.Lock()
        self._accepted: dict[str, deque[int]] = {}

    def _forget_old_keys(self, start: int) -> None:
        for key in [k for k, times in self._accepted.items() if times[-1] <= start]:
            del self._accepted[key]

    def wait_ms(self, key: str) -> int:
        """Count one request and return 0, or how long the caller must wait."""
        with self._lock:
            now = self._clock.monotonic_ms()
            start = now - WINDOW_MS
            times = self._accepted.get(key)
            if times is None:
                if len(self._accepted) >= self._max_keys:
                    self._forget_old_keys(start)
                if len(self._accepted) >= self._max_keys:
                    return WINDOW_MS
                times = self._accepted[key] = deque()
            while times and times[0] <= start:
                times.popleft()
            if len(times) >= self._limit:
                return times[0] - start
            times.append(now)
            return 0


class AiRateLimits:
    """The two limiters of one app. Signed-out traffic can never use up a user's limit."""

    def __init__(self, clock: MonotonicClock | None = None) -> None:
        self.users = RateLimiter(USER_LIMIT, clock)
        self.addresses = RateLimiter(ADDRESS_LIMIT, clock)


def address_key(request: Request) -> str:
    """The direct peer address; an IPv6 address counts as its /64 network."""
    host = request.client.host if request.client is not None else ""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "unknown"
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network((int(address), _IPV6_NETWORK_BITS), strict=False))
    return str(address)


async def limit_ai_requests(request: Request) -> None:
    """Dependency of every AI endpoint: ``429 rate_limited`` over the limit."""
    limits: AiRateLimits = request.app.state.ai_rate_limits
    actor = await optional_actor(request)
    if actor is not None:
        wait = limits.users.wait_ms(actor.uid)
    else:
        wait = limits.addresses.wait_ms(address_key(request))
    if wait:
        raise ApiError(RATE_LIMITED, {"Retry-After": str(math.ceil(wait / 1000))})


AiRateLimit = Annotated[None, Depends(limit_ai_requests)]


async def limit_writes(request: Request) -> None:
    """Route dependency of every write: ``429 rate_limited`` over ``WRITE_LIMIT`` a minute.

    Signed-in routes only; ``ApiRoute`` has already authenticated, so this reads the cached
    caller and never trusts anything the client sends about who it is.
    """
    limits: RateLimiter = request.app.state.write_rate_limits
    actor = await authenticate(request)
    wait = limits.wait_ms(actor.uid)
    if wait:
        raise ApiError(RATE_LIMITED, {"Retry-After": str(math.ceil(wait / 1000))})


WRITE_LIMITED: Final[list[DependsParam]] = [Depends(limit_writes)]
