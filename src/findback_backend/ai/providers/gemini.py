"""Cloud AI through Google Gemini, with the official ``google-genai`` SDK (section 8.1).

Off unless it is configured: the app builds it only when AI providers are active, an
API key is set and the SDK is installed. It never runs in tests (fakes only).

* The privacy guard runs before ``_send`` (``CloudProvider.generate`` cannot be
  replaced), so a ``PRIVATE`` part never reaches this module's network code.
* Instructions go into the system role; user data only into the user message.
* The reply must be JSON following the task's schema. It is still untrusted text:
  the tasks check every field themselves.
* Failures become ``AIUnavailableError`` with a fixed reason. The SDK's own message is
  never kept, logged or returned, because it could quote the request.
* The key, the endpoint (the Gemini Developer API), the API version (``v1``) and the
  backend (never Vertex AI) are passed explicitly, so the SDK takes none of them from
  the environment.
* The HTTP client follows no redirect and ignores proxy and ``.netrc`` settings of the
  environment (``trust_env=False``).
* Some SDK environment variables cannot be overridden by arguments: one swaps the HTTP
  library, others switch to recorded replies, and ``SSL_CERT_FILE``/``SSL_CERT_DIR``
  replace the trusted certificates, which would allow interception. If any of
  ``STEERING_ENV`` is set, the provider is not built and cloud AI stays off.

The SDK is loaded when the provider is built, not when this module is imported, so the
app still starts, without a cloud provider, where the SDK is not installed.
"""

import importlib
import logging
import os
import re
from collections.abc import Callable, Mapping
from typing import Any, Final, Protocol, Self

from findback_backend.ai.providers.base import (
    AI_TIMEOUT_SECONDS,
    OVERLOADED,
    SERVER_ERROR,
    AIUnavailableError,
    CloudProvider,
    ProviderReply,
)
from findback_backend.ai.sensitivity import AIRequest, TextPart
from findback_backend.settings import GEMINI_MODEL_PATTERN, Settings

logger = logging.getLogger("findback.ai")

SDK_MODULE: Final = "google.genai.client"  # holds Client and DebugConfig
GEMINI_BASE_URL: Final = "https://generativelanguage.googleapis.com/"
GEMINI_API_VERSION: Final = "v1"
# SDK settings read from the environment that could send the key and data elsewhere,
# change the API, swap the HTTP library, replay recorded answers or change which
# certificates are trusted. Any of them set (non-empty) keeps Gemini off.
STEERING_ENV: Final = (
    "GOOGLE_GEMINI_BASE_URL",
    "GOOGLE_VERTEX_BASE_URL",
    "GOOGLE_GENAI_API_VERSION",
    "GOOGLE_GENAI_HTTP_CLIENT",
    "GOOGLE_GENAI_USE_VERTEXAI",
    "GOOGLE_GENAI_USE_ENTERPRISE",
    "GOOGLE_GENAI_CLIENT_MODE",
    "GOOGLE_GENAI_REPLAYS_DIRECTORY",
    "GOOGLE_GENAI_REPLAY_ID",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
)
MAX_OUTPUT_TOKENS: Final = 4_096  # as for Ollama: room for 20 ranked matches
MAX_REPLY_CHARS: Final = 256 * 1024
IMAGE_ONLY_TEXT: Final = "The photo is attached."
JPEG: Final = "image/jpeg"
MODEL_NAME: Final = re.compile(GEMINI_MODEL_PATTERN)

# HTTP status of the SDK's error -> fixed, loggable reason.
_STATUS_REASONS: Final = {
    400: "bad_request",
    401: "auth",
    403: "auth",
    404: "no_model",
    408: "timeout",
    429: "rate_limited",
    500: SERVER_ERROR,
    502: SERVER_ERROR,
    503: OVERLOADED,
    504: "timeout",
}
# Why the model stopped. Anything but STOP gives no usable answer.
_FINISH_REASONS: Final = {
    "MAX_TOKENS": "incomplete",
    "SAFETY": "blocked",
    "RECITATION": "blocked",
    "BLOCKLIST": "blocked",
    "PROHIBITED_CONTENT": "blocked",
    "SPII": "blocked",
    "IMAGE_SAFETY": "blocked",
}


class GenaiModels(Protocol):
    """The part of ``google.genai.Client.models`` this provider uses."""

    def generate_content(self, *, model: str, contents: Any, config: Any) -> Any: ...


class GenaiClient(Protocol):
    @property
    def models(self) -> GenaiModels: ...


type ClientFactory = Callable[[str, float], GenaiClient]


class UnsafeEnvironmentError(RuntimeError):
    """SDK settings are present in the environment. Holds their names, never values."""

    def __init__(self, names: list[str]) -> None:
        super().__init__(", ".join(names))
        self.names = names


def steering_variables(environ: Mapping[str, str] | None = None) -> list[str]:
    """The names of ``STEERING_ENV`` variables set to a non-empty value."""
    env = os.environ if environ is None else environ
    return [name for name in STEERING_ENV if env.get(name, "").strip()]


def client_options(api_key: str, timeout_seconds: float) -> dict[str, Any]:
    """Every ``Client`` argument that decides where requests go and how."""
    return {
        "api_key": api_key,
        "vertexai": False,
        "http_options": {
            "base_url": GEMINI_BASE_URL,
            "api_version": GEMINI_API_VERSION,
            "timeout": round(timeout_seconds * 1000),  # milliseconds
            "client_args": {"follow_redirects": False, "trust_env": False},
        },
    }


def sdk_client(api_key: str, timeout_seconds: float) -> GenaiClient:
    """A real SDK client for the Gemini Developer API.

    Raises ``UnsafeEnvironmentError`` if the environment would steer the SDK, and
    ``ImportError`` without the SDK.
    """
    found = steering_variables()
    if found:
        raise UnsafeEnvironmentError(found)
    sdk = importlib.import_module(SDK_MODULE)
    # Explicit, so the record/replay test modes can never come from the environment.
    debug = sdk.DebugConfig(client_mode=None, replays_directory=None, replay_id=None)
    client: GenaiClient = sdk.Client(**client_options(api_key, timeout_seconds), debug_config=debug)
    return client


def model_name_problem(name: str) -> str | None:
    if MODEL_NAME.fullmatch(name) is None:
        return "the Gemini model must be a plain model name such as gemini-2.5-flash-lite"
    return None


class GeminiProvider(CloudProvider):
    def __init__(self, client: GenaiClient, model: str) -> None:
        problem = model_name_problem(model)
        if problem is not None:
            raise ValueError(problem)
        self._client = client
        self._model = model

    def __repr__(self) -> str:  # the client may hold the key: never show it
        return f"GeminiProvider(model={self._model!r})"

    @classmethod
    def from_settings(
        cls, settings: Settings, client_factory: ClientFactory = sdk_client
    ) -> Self | None:
        """None unless AI providers are active, a key is set, the environment does not
        steer the SDK and the SDK can be loaded."""
        if not settings.ai_providers_active or settings.gemini_api_key is None:
            return None
        key = settings.gemini_api_key.get_secret_value()
        if not key.strip():
            return None
        try:
            client = client_factory(key, AI_TIMEOUT_SECONDS)
        except UnsafeEnvironmentError as exc:
            logger.warning("Gemini is off: the environment sets %s", ", ".join(exc.names))
            return None
        except ImportError:
            logger.warning(
                "Gemini is configured but google-genai is not installed: cloud AI is off"
            )
            return None
        return cls(client, settings.gemini_model)

    def _send(self, request: AIRequest) -> ProviderReply:
        config = {
            "system_instruction": request.instructions,
            "response_mime_type": "application/json",
            "response_json_schema": dict(request.schema),
            "temperature": 0,
            "candidate_count": 1,
            "max_output_tokens": MAX_OUTPUT_TOKENS,
        }
        try:
            response = self._client.models.generate_content(
                model=self._model, contents=_contents(request), config=config
            )
        except Exception as exc:
            raise AIUnavailableError(_error_reason(exc)) from None
        return ProviderReply(_reply_text(response), self._model)


def _contents(request: AIRequest) -> list[dict[str, Any]]:
    """One user message: the text parts, then the images, in the task's order."""
    parts: list[dict[str, Any]] = []
    for part in request.parts:
        if isinstance(part, TextPart):
            parts.append({"text": part.text})
        else:  # ImagePart: Part has no third kind
            parts.append({"inline_data": {"mime_type": JPEG, "data": part.jpeg}})
    if not any("text" in part for part in parts):
        parts.insert(0, {"text": IMAGE_ONLY_TEXT})
    return [{"role": "user", "parts": parts}]


def _error_reason(exc: Exception) -> str:
    """A fixed label for an SDK or transport failure. Never the exception's message."""
    code = getattr(exc, "code", None)
    if isinstance(code, int) and not isinstance(code, bool):
        return _STATUS_REASONS.get(code, f"status_{code}" if 400 <= code < 600 else "error")
    if isinstance(exc, TimeoutError) or "Timeout" in type(exc).__name__:
        return "timeout"
    if isinstance(exc, OSError) or "Connect" in type(exc).__name__:
        return "connection"
    return "error"


def _name(value: Any) -> str:
    """An SDK enum member, or its plain value, as text."""
    return str(getattr(value, "name", None) or value or "")


def _reply_text(response: Any) -> str:
    """The answer's text, only from one complete, unblocked candidate."""
    feedback = getattr(response, "prompt_feedback", None)
    if feedback is not None and getattr(feedback, "block_reason", None):
        raise AIUnavailableError("blocked")
    candidates = getattr(response, "candidates", None)
    if not isinstance(candidates, (list, tuple)) or not candidates:
        raise AIUnavailableError("bad_response")
    candidate = candidates[0]
    finish = _name(getattr(candidate, "finish_reason", None))
    if finish and finish != "STOP":
        raise AIUnavailableError(_FINISH_REASONS.get(finish, "incomplete"))
    content = getattr(candidate, "content", None)
    parts = getattr(content, "parts", None)
    if not isinstance(parts, (list, tuple)):
        raise AIUnavailableError("bad_response")
    texts = [
        part.text
        for part in parts
        if isinstance(getattr(part, "text", None), str) and not getattr(part, "thought", False)
    ]
    text = "".join(texts)
    if not text.strip():
        raise AIUnavailableError("bad_response")
    if len(text) > MAX_REPLY_CHARS:
        raise AIUnavailableError("too_large")
    return text
