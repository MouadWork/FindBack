"""The provider interface and the errors every provider uses.

``CloudProvider`` is the base of ``GeminiProvider``, with the privacy guard inside
``generate`` (architecture section 8.2).
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, ClassVar, Final, final

from findback_backend.ai.privacy_guard import require_public
from findback_backend.ai.sensitivity import AIRequest
from findback_contracts.enums import InferenceSource

AI_TIMEOUT_SECONDS: Final = 25.0  # per AI call, as in the original
# The provider's own server failed: asking again a moment later often works. Not a full
# quota, a refused key or a blocked answer, where asking again only costs.
SERVER_ERROR: Final = "server_error"
OVERLOADED: Final = "overloaded"
PASSING_REASONS: Final = frozenset({SERVER_ERROR, OVERLOADED})


class AIUnavailableError(Exception):
    """No usable answer. ``reason`` is a fixed label, safe to log; callers use a fallback."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class AIBusyError(AIUnavailableError):
    """All AI call slots are taken."""

    def __init__(self) -> None:
        super().__init__("busy")


@dataclass(frozen=True)
class ProviderReply:
    """The model's raw text. Untrusted."""

    text: str = field(repr=False)
    model: str


class LocalProvider(ABC):
    """Runs on the FindBack server's own machine or private network."""

    source: ClassVar[InferenceSource] = InferenceSource.LOCAL_SERVER

    @abstractmethod
    def generate(self, request: AIRequest) -> ProviderReply: ...

    def ready(self) -> bool:
        """Whether it can answer now, checked without running a model."""
        return True


class CloudProvider(ABC):
    """Sends data to another company. Every call passes the privacy guard first.

    Subclasses implement ``_send``. They cannot replace ``generate``, so the guard holds
    even if the routing were wrong.
    """

    source: ClassVar[InferenceSource] = InferenceSource.CLOUD_GEMINI

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "generate" in cls.__dict__:
            raise TypeError("a cloud provider must not replace the guarded generate()")

    @final
    def generate(self, request: AIRequest) -> ProviderReply:
        require_public(request.parts)
        return self._send(request)

    @abstractmethod
    def _send(self, request: AIRequest) -> ProviderReply: ...
