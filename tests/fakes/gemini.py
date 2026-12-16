"""A stand-in for the ``google-genai`` SDK client. It sends nothing anywhere.

Responses imitate the SDK's shape (``candidates[0].content.parts[].text`` with a
``finish_reason``), so ``GeminiProvider`` is tested exactly as it reads real ones.
"""

import json
from dataclasses import dataclass, field
from enum import Enum
from types import SimpleNamespace
from typing import Any

from findback_backend.ai.providers.gemini import GeminiProvider

FAKE_KEY = "fake-gemini-key-0123456789"
MODEL = "gemini-test-model"


class FinishReason(Enum):
    """Like the SDK's enum: the provider reads ``.name``."""

    STOP = "STOP"
    MAX_TOKENS = "MAX_TOKENS"
    SAFETY = "SAFETY"
    OTHER = "OTHER"


class FakeApiError(Exception):
    """Like ``google.genai.errors.APIError``: an HTTP ``code`` and a message."""

    def __init__(self, code: int, message: str = "") -> None:
        super().__init__(f"{code} {message}")
        self.code = code


class ReadTimeout(Exception):  # noqa: N818 (named like httpx's, which the SDK raises)
    pass


def response(
    *texts: str,
    finish: Any = FinishReason.STOP,
    thought: str | None = None,
    blocked: str | None = None,
) -> Any:
    parts = [SimpleNamespace(text=text, thought=None) for text in texts]
    if thought is not None:
        parts.insert(0, SimpleNamespace(text=thought, thought=True))
    candidate = SimpleNamespace(content=SimpleNamespace(parts=parts), finish_reason=finish)
    feedback = SimpleNamespace(block_reason=blocked) if blocked else None
    return SimpleNamespace(candidates=[candidate], prompt_feedback=feedback)


def answer(data: Any) -> Any:
    """A complete response whose text is ``data`` as JSON."""
    return response(data if isinstance(data, str) else json.dumps(data))


@dataclass
class FakeModels:
    reply: Any = field(default_factory=lambda: answer({}))
    calls: list[dict[str, Any]] = field(default_factory=list)

    def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
        self.calls.append({"model": model, "contents": contents, "config": config})
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self.reply


@dataclass
class FakeGenaiClient:
    models: FakeModels = field(default_factory=FakeModels)


def gemini(reply: Any = None) -> tuple[GeminiProvider, FakeModels]:
    """A real ``GeminiProvider`` over a fake SDK client, and the client's call log."""
    client = FakeGenaiClient()
    if reply is not None:
        client.models.reply = reply
    return GeminiProvider(client, MODEL), client.models
