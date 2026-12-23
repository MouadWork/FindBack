"""Chooses the provider for a task (architecture section 8.2).

* ``LOCAL_ONLY`` routers hold no cloud provider at all.
* ``PREFER_LOCAL`` may go on to the cloud only if every part is ``PUBLIC``.
* ``PREFER_CLOUD`` and ``CLOUD_ONLY`` refuse a request with a private part outright.

The cloud provider checks the parts again itself. When its server fails (Google advises to
try again), the same request is sent up to twice more; each try counts in the daily cap.
"""

import logging
import time
from dataclasses import dataclass, field
from functools import partial
from typing import Final

from findback_backend.ai.limits import AICallPool, DailyCap
from findback_backend.ai.modes import AIMode
from findback_backend.ai.privacy_guard import all_public, require_public
from findback_backend.ai.providers.base import (
    PASSING_REASONS,
    AIBusyError,
    AIUnavailableError,
    CloudProvider,
    LocalProvider,
    ProviderReply,
)
from findback_backend.ai.sensitivity import AIRequest
from findback_contracts.enums import InferenceSource

logger = logging.getLogger("findback.ai")

CLOUD_RETRY_WAITS: Final = (1.0, 2.0)  # seconds before the second and the third try
# No new try later than this after the first one: the caller waits 25 seconds in all.
CLOUD_RETRY_WINDOW_SECONDS: Final = 10.0


@dataclass(frozen=True)
class AIProviders:
    """The configured providers. Both are absent unless the app is given some."""

    local: LocalProvider | None = None
    cloud: CloudProvider | None = None


@dataclass(frozen=True)
class AIReply:
    """A model's raw answer and where it came from. ``text`` is untrusted."""

    text: str = field(repr=False)
    source: InferenceSource
    model: str
    latency_ms: int


class AIRouter:
    """Sends one task's requests to the providers its mode allows."""

    def __init__(
        self,
        mode: AIMode,
        pool: AICallPool,
        cloud_cap: DailyCap,
        *,
        local: LocalProvider | None = None,
        cloud: CloudProvider | None = None,
        retry_waits: tuple[float, ...] = CLOUD_RETRY_WAITS,
    ) -> None:
        if mode is AIMode.LOCAL_ONLY and cloud is not None:
            raise ValueError("a local-only router must not have a cloud provider")
        if isinstance(local, CloudProvider):
            raise ValueError("a cloud provider must not take the local place")
        self._mode = mode
        self._pool = pool
        self._cloud_cap = cloud_cap
        self._local = local
        self._cloud = cloud
        self._retry_waits = retry_waits

    def _order(self, request: AIRequest) -> tuple[LocalProvider | CloudProvider | None, ...]:
        if self._mode is AIMode.LOCAL_ONLY:
            return (self._local,)
        if self._mode is AIMode.PREFER_LOCAL:
            return (self._local, self._cloud if all_public(request.parts) else None)
        require_public(request.parts)
        if self._mode is AIMode.PREFER_CLOUD:
            return (self._cloud, self._local)
        return (self._cloud,)

    def _call(self, provider: LocalProvider | CloudProvider, request: AIRequest) -> ProviderReply:
        if not isinstance(provider, CloudProvider):
            return provider.generate(request)
        started = time.monotonic()
        for wait in self._retry_waits:
            try:
                return self._ask_cloud(provider, request)
            except AIUnavailableError as exc:
                late = time.monotonic() - started + wait > CLOUD_RETRY_WINDOW_SECONDS
                if exc.reason not in PASSING_REASONS or late:
                    raise
                logger.warning("ai task %s: %s, trying again", request.task, exc.reason)
            time.sleep(wait)
        return self._ask_cloud(provider, request)

    def _ask_cloud(self, provider: CloudProvider, request: AIRequest) -> ProviderReply:
        if not self._cloud_cap.take():
            raise AIUnavailableError("daily_cap")
        return provider.generate(request)

    def generate(self, request: AIRequest) -> AIReply:
        """The first answer a provider gives, or ``AIUnavailableError``."""
        error = AIUnavailableError("not_configured")
        for provider in self._order(request):
            if provider is None:
                continue
            started = time.monotonic()
            try:
                reply = self._pool.run(partial(self._call, provider, request))
            except AIUnavailableError as exc:
                logger.warning(
                    "ai task %s: %s failed (%s)", request.task, provider.source, exc.reason
                )
                if isinstance(exc, AIBusyError):  # the slots are shared: no second try
                    raise
                error = exc
                continue
            latency_ms = round((time.monotonic() - started) * 1000)
            return AIReply(reply.text, provider.source, reply.model, latency_ms)
        raise error


class AIRouters:
    """Builds a router per mode. Only this class hands a cloud provider to a router."""

    def __init__(
        self,
        providers: AIProviders,
        pool: AICallPool,
        cloud_cap: DailyCap,
        *,
        retry_waits: tuple[float, ...] = CLOUD_RETRY_WAITS,
    ) -> None:
        self._providers = providers
        self._pool = pool
        self._cloud_cap = cloud_cap
        self._retry_waits = retry_waits

    def for_mode(self, mode: AIMode) -> AIRouter:
        cloud = None if mode is AIMode.LOCAL_ONLY else self._providers.cloud
        return AIRouter(
            mode,
            self._pool,
            self._cloud_cap,
            local=self._providers.local,
            cloud=cloud,
            retry_waits=self._retry_waits,
        )
