"""Local-only AI for the offline evaluation tools (never imported by the app).

The app builds Ollama in its container, from its settings. The evaluation tools build it
here instead, from their own arguments, as ``evaluate_detector`` builds its detector: a
loopback Ollama only (``OllamaProvider`` refuses other addresses and Ollama cloud models),
no cloud provider, and a cloud cap of zero. So nothing a tool reads leaves the computer.
"""

from typing import Final

from findback_backend.ai.limits import AICallPool, DailyCap
from findback_backend.ai.providers.base import LocalProvider
from findback_backend.ai.providers.ollama import OllamaProvider
from findback_backend.ai.router import AIProviders, AIRouters
from findback_backend.domain.clock import SystemClock

DEFAULT_OLLAMA_URL: Final = "http://127.0.0.1:11434"


def local_ollama(
    url: str, *, text_model: str | None = None, vision_model: str | None = None
) -> OllamaProvider:
    """``ValueError`` for a non-loopback address or an Ollama cloud model."""
    return OllamaProvider(url, text_model=text_model, vision_model=vision_model)


def local_routers(local: LocalProvider) -> AIRouters:
    """Local only: no cloud provider exists, and the cloud cap is zero."""
    return AIRouters(AIProviders(local=local, cloud=None), AICallPool(), DailyCap(0, SystemClock()))
