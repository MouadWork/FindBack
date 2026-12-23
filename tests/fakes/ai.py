"""Fake AI providers. No test ever uses a real one (architecture section 9)."""

import json
import threading
from collections.abc import Callable
from typing import Any

from findback_backend.ai.limits import AICallPool, DailyCap
from findback_backend.ai.providers.base import (
    AIUnavailableError,
    CloudProvider,
    LocalProvider,
    ProviderReply,
)
from findback_backend.ai.router import AIProviders, AIRouters
from findback_backend.ai.sensitivity import AIRequest, TextPart
from tests.fakes.clock import FakeClock

LOCAL_MODEL, CLOUD_MODEL = "fake-local", "fake-cloud"

type Answer = str | dict[str, Any] | Exception | Callable[[AIRequest], str]


def _text(answer: Answer, request: AIRequest) -> str:
    if isinstance(answer, Exception):
        raise answer
    if callable(answer):
        return answer(request)
    return answer if isinstance(answer, str) else json.dumps(answer)


class FakeLocal(LocalProvider):
    def __init__(self, answer: Answer = "{}") -> None:
        self.answer = answer
        self.requests: list[AIRequest] = []

    def generate(self, request: AIRequest) -> ProviderReply:
        self.requests.append(request)
        return ProviderReply(_text(self.answer, request), LOCAL_MODEL)


class FakeCloud(CloudProvider):
    """Stands in for Gemini, behind the real privacy guard. Sends nothing anywhere."""

    def __init__(self, answer: Answer = "{}") -> None:
        self.answer = answer
        self.requests: list[AIRequest] = []

    def _send(self, request: AIRequest) -> ProviderReply:
        self.requests.append(request)
        return ProviderReply(_text(self.answer, request), CLOUD_MODEL)


DOWN = AIUnavailableError("down")


def routers(
    local: LocalProvider | None = None,
    cloud: CloudProvider | None = None,
    *,
    pool: AICallPool | None = None,
    cap: int = 1000,
) -> AIRouters:
    return AIRouters(
        AIProviders(local, cloud),
        pool or AICallPool(),
        DailyCap(cap, FakeClock()),
        retry_waits=(0.0, 0.0),  # the app waits 1 and 2 seconds
    )


def text_of(request: AIRequest) -> str:
    """Everything textual a provider would see."""
    texts = [part.text for part in request.parts if isinstance(part, TextPart)]
    return "\n".join([request.instructions, *texts])


class Gate:
    """A provider call that blocks until the test opens the gate."""

    def __init__(self) -> None:
        self.open = threading.Event()
        self.started = threading.Semaphore(0)

    def __call__(self, _request: AIRequest | None = None) -> str:
        self.started.release()
        assert self.open.wait(10)
        return "{}"
