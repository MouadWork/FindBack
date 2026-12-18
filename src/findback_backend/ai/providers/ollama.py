"""Local AI through Ollama's HTTP API (architecture section 8.1).

Built by the service container from the settings, only when AI providers are active
and a local model is named (``FINDBACK_OLLAMA_TEXT_MODEL`` / ``..._VISION_MODEL``).

Private content passes through here, so it must not leave the machine:

* the address must be loopback, or an explicitly allowed private one;
* ``localhost`` is replaced by ``127.0.0.1``, so no name lookup can point elsewhere;
* proxy settings of the environment are ignored and redirects are never followed;
* Ollama's own cloud models are refused. A local Ollama forwards those to a remote
  server, so a loopback address alone proves nothing.

The only module besides the sign-in adapters that may use httpx (approved for Phase 8).
"""

import base64
import json
import time
from typing import Any, Final, Self
from urllib.parse import urlsplit

import httpx

from findback_backend.ai.providers.base import (
    AI_TIMEOUT_SECONDS,
    AIUnavailableError,
    LocalProvider,
    ProviderReply,
)
from findback_backend.ai.sensitivity import AIRequest, ImagePart, TextPart
from findback_backend.security.ollama_url import ollama_url_problem
from findback_backend.settings import Settings

CHAT_PATH: Final = "/api/chat"
TAGS_PATH: Final = "/api/tags"
CONNECT_TIMEOUT_SECONDS: Final = 2.0
READY_TIMEOUT_SECONDS: Final = 3.0
MAX_RESPONSE_BYTES: Final = 256 * 1024
# Room for the longest prompt (20 match candidates); Ollama silently cuts longer ones.
OPTIONS: Final = {"temperature": 0, "num_ctx": 16_384, "num_predict": 4_096}
IMAGE_ONLY_TEXT: Final = "The photo is attached."


def _is_cloud_model(name: str) -> bool:
    """``glm-4.6:cloud``, ``gpt-oss:120b-cloud`` and the like."""
    return name.strip().lower().endswith("cloud")


def _full_name(name: str) -> str:
    """Ollama's own default: a model named without a tag means ``:latest``."""
    name = name.strip().lower()
    return name if ":" in name else f"{name}:latest"


def _address(base_url: str) -> str:
    parsed = urlsplit(base_url)
    host = parsed.hostname or ""
    if host == "localhost":
        host = "127.0.0.1"
    elif ":" in host:
        host = f"[{host}]"
    port = f":{parsed.port}" if parsed.port is not None else ""
    return f"{parsed.scheme}://{host}{port}"


class OllamaProvider(LocalProvider):
    def __init__(
        self,
        base_url: str,
        *,
        text_model: str | None,
        vision_model: str | None,
        allow_private_network: bool = False,
        timeout_seconds: float = AI_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        problem = ollama_url_problem(base_url, allow_private_network=allow_private_network)
        if problem is not None:
            raise ValueError(problem)
        if any(_is_cloud_model(name) for name in (text_model, vision_model) if name):
            raise ValueError("an Ollama cloud model does not run locally")
        self._text_model = text_model
        self._vision_model = vision_model
        self._timeout = timeout_seconds
        self._client = httpx.Client(
            base_url=_address(base_url),
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS),
            headers={"Accept-Encoding": "identity"},
            transport=transport,
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> Self | None:
        """None unless AI providers are active and at least one model is named."""
        if not settings.ai_providers_active:
            return None
        if not (settings.ollama_text_model or settings.ollama_vision_model):
            return None
        return cls(
            settings.ollama_base_url,
            text_model=settings.ollama_text_model,
            vision_model=settings.ollama_vision_model,
            allow_private_network=settings.ollama_allow_private_network,
        )

    def close(self) -> None:
        self._client.close()

    @property
    def models(self) -> tuple[str, ...]:
        return tuple(name for name in (self._text_model, self._vision_model) if name)

    def ready(self) -> bool:
        """Whether the server answers and has every configured model. Runs no model."""
        try:
            raw = self._read("GET", TAGS_PATH, None, timeout_seconds=READY_TIMEOUT_SECONDS)
            listed = json.loads(raw).get("models")
            names = {_full_name(entry["name"]) for entry in listed}
        except (AIUnavailableError, httpx.HTTPError, ValueError, RecursionError):
            return False
        except (AttributeError, KeyError, TypeError):  # not the shape Ollama answers with
            return False
        return all(_full_name(model) in names for model in self.models)

    def generate(self, request: AIRequest) -> ProviderReply:
        images = [
            base64.b64encode(part.jpeg).decode("ascii")
            for part in request.parts
            if isinstance(part, ImagePart)
        ]
        texts = [part.text for part in request.parts if isinstance(part, TextPart)]
        model = self._vision_model if images else self._text_model
        if not model:
            raise AIUnavailableError("no_model")
        message: dict[str, Any] = {"role": "user", "content": "\n".join(texts) or IMAGE_ONLY_TEXT}
        if images:
            message["images"] = images
        body = {
            "model": model,
            "messages": [{"role": "system", "content": request.instructions}, message],
            "format": request.schema,
            "stream": False,
            # A "thinking" model (qwen3-vl, the approved vision model) otherwise thinks by
            # default: it spent all 4,096 output tokens thinking on a photo description
            # and gave no answer (live, 2026-12-18). Models without thinking ignore it.
            "think": False,
            "options": OPTIONS,
        }
        try:
            raw = self._read("POST", CHAT_PATH, body)
        except httpx.TimeoutException:
            raise AIUnavailableError("timeout") from None
        except httpx.HTTPError:
            raise AIUnavailableError("connection") from None
        return ProviderReply(_content(raw), model)

    def _read(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None,
        *,
        timeout_seconds: float | None = None,
    ) -> bytes:
        """The whole answer. httpx limits each read; the deadline limits all of them."""
        limit = self._timeout if timeout_seconds is None else timeout_seconds
        deadline = time.monotonic() + limit
        received = bytearray()
        timeout = httpx.Timeout(limit, connect=CONNECT_TIMEOUT_SECONDS)
        with self._client.stream(method, path, json=body, timeout=timeout) as response:
            if response.status_code != httpx.codes.OK:  # a redirect is refused here too
                raise AIUnavailableError(f"status_{response.status_code}")
            for chunk in response.iter_raw():
                received += chunk
                if len(received) > MAX_RESPONSE_BYTES:
                    raise AIUnavailableError("too_large")
                if time.monotonic() > deadline:
                    raise AIUnavailableError("timeout")
        return bytes(received)


def _content(raw: bytes) -> str:
    """The model's text, from a complete, locally made answer only."""
    try:
        answer = json.loads(raw)
    except (ValueError, RecursionError):
        raise AIUnavailableError("bad_response") from None
    if not isinstance(answer, dict):
        raise AIUnavailableError("bad_response")
    if answer.get("remote_host") or answer.get("remote_model"):
        raise AIUnavailableError("remote_model")
    if answer.get("done") is not True or answer.get("done_reason") == "length":
        raise AIUnavailableError("incomplete")
    message = answer.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise AIUnavailableError("bad_response")
    return content
