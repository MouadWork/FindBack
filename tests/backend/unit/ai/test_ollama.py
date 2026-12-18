"""The Ollama provider, with mocked HTTP only: no connection is ever opened."""

import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest

from findback_backend.ai.modes import AIMode
from findback_backend.ai.providers import ollama
from findback_backend.ai.providers.base import AIUnavailableError
from findback_backend.ai.providers.ollama import MAX_RESPONSE_BYTES, OllamaProvider
from findback_backend.ai.sensitivity import AIRequest, ImagePart, Sensitivity, TextPart
from findback_backend.ai.tasks.sensitive_check import check_photo
from findback_backend.settings import Environment, Settings
from tests._factories import settings_for
from tests.fakes.ai import routers

PRIVATE = Sensitivity.PRIVATE
TEXT = AIRequest(
    "probe", "the rules", (TextPart("one", PRIVATE), TextPart("two", PRIVATE)), {"a": 1}
)
IMAGE = AIRequest("probe", "the rules", (ImagePart(b"jpeg", PRIVATE),), {})

type Handler = Callable[[httpx.Request], httpx.Response]


def answer(content: object = "{}", **changes: Any) -> dict[str, Any]:
    message = {"role": "assistant", "content": content}
    return {"model": "m", "message": message, "done": True, "done_reason": "stop", **changes}


class Body(httpx.SyncByteStream):
    def __init__(self, content: bytes) -> None:
        self.content = content

    def __iter__(self) -> Iterator[bytes]:
        yield self.content


class Server:
    def __init__(self, reply: httpx.Response | Handler | None = None) -> None:
        self.reply = reply or httpx.Response(200, json=answer())
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self.reply if isinstance(self.reply, httpx.Response) else self.reply(request)
        if not reply.is_stream_consumed:
            return reply
        # A mocked body counts as already read; a real one arrives as a stream.
        return httpx.Response(reply.status_code, headers=reply.headers, stream=Body(reply.content))

    def provider(self, url: str = "http://127.0.0.1:11434", **options: Any) -> OllamaProvider:
        models = {"text_model": "text-m", "vision_model": "vision-m"}
        return OllamaProvider(url, transport=httpx.MockTransport(self), **{**models, **options})


def failure(reply: httpx.Response | Handler, **options: Any) -> str:
    with pytest.raises(AIUnavailableError) as caught:
        Server(reply).provider(**options).generate(TEXT)
    assert caught.value.__cause__ is None
    return caught.value.reason


# --- What is sent -----------------------------------------------------------------------


def test_text_request() -> None:
    server = Server(httpx.Response(200, json=answer('{"x": 1}')))
    reply = server.provider().generate(TEXT)
    assert (reply.text, reply.model) == ('{"x": 1}', "text-m")
    (request,) = server.requests
    assert (request.method, str(request.url)) == ("POST", "http://127.0.0.1:11434/api/chat")
    assert json.loads(request.content) == {
        "model": "text-m",
        "messages": [
            {"role": "system", "content": "the rules"},
            {"role": "user", "content": "one\ntwo"},
        ],
        "format": {"a": 1},
        "stream": False,
        "think": False,
        "options": ollama.OPTIONS,
    }
    assert "authorization" not in request.headers
    assert "cookie" not in request.headers


def test_image_request_uses_the_vision_model() -> None:
    server = Server()
    assert server.provider().generate(IMAGE).model == "vision-m"
    body = json.loads(server.requests[0].content)
    assert body["model"] == "vision-m"
    # Regression (2026-12-18): qwen3-vl thought until the output cap and never answered.
    assert body["think"] is False
    assert body["messages"][1] == {
        "role": "user",
        "content": ollama.IMAGE_ONLY_TEXT,
        "images": ["anBlZw=="],
    }


@pytest.mark.parametrize(
    ("missing", "request_"), [("text_model", TEXT), ("vision_model", IMAGE)], ids=["text", "image"]
)
def test_a_missing_model_is_unavailable_without_any_request(
    missing: str, request_: AIRequest
) -> None:
    server = Server()
    options: dict[str, Any] = {missing: None}
    with pytest.raises(AIUnavailableError, match="no_model"):
        server.provider(**options).generate(request_)
    assert server.requests == []


# --- Where it may go -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://8.8.8.8:11434",
        "https://ollama.com",
        "http://169.254.169.254",
        "http://192.168.1.20:11434",
        "http://localhost.evil.example:11434",
        "http://127.0.0.1@evil.example:11434",
        "http://127.0.0.1:11434/path",
        "ftp://127.0.0.1",
    ],
)
def test_unsafe_addresses_are_refused_by_the_provider_itself(url: str) -> None:
    with pytest.raises(ValueError, match="Ollama"):
        Server().provider(url)


@pytest.mark.parametrize(
    ("url", "target"),
    [
        ("http://localhost:11434", "http://127.0.0.1:11434"),  # no name lookup
        ("http://LOCALHOST", "http://127.0.0.1"),
        ("http://[::1]:11434/", "http://[::1]:11434"),
        ("https://127.0.0.1:8443", "https://127.0.0.1:8443"),
    ],
)
def test_loopback_addresses(url: str, target: str) -> None:
    server = Server()
    server.provider(url).generate(TEXT)
    assert str(server.requests[0].url) == target + "/api/chat"


def test_private_network_only_when_allowed() -> None:
    server = Server()
    server.provider("http://192.168.1.20:11434", allow_private_network=True).generate(TEXT)
    assert server.requests[0].url.host == "192.168.1.20"


def test_environment_proxies_and_logins_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "all_proxy"):
        monkeypatch.setenv(name, "http://proxy.evil.example:3128")
    with httpx.Client() as careless:
        assert careless._mounts  # control: httpx would use the proxy by default
    provider = OllamaProvider("http://127.0.0.1:11434", text_model="m", vision_model=None)
    try:
        assert provider._client._mounts == {}
        assert provider._client.trust_env is False
    finally:
        provider.close()


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirects_are_never_followed(status: int) -> None:
    server = Server(httpx.Response(status, headers={"Location": "https://evil.example/api/chat"}))
    with pytest.raises(AIUnavailableError, match=f"status_{status}"):
        server.provider().generate(TEXT)
    assert len(server.requests) == 1


@pytest.mark.parametrize("name", ["glm-4.6:cloud", "gpt-oss:120b-cloud", " Model:CLOUD "])
@pytest.mark.parametrize("place", ["text_model", "vision_model"])
def test_ollama_cloud_models_are_refused(name: str, place: str) -> None:
    """A local Ollama forwards these to a remote server."""
    options: dict[str, Any] = {place: name}
    with pytest.raises(ValueError, match="does not run locally"):
        Server().provider(**options)


@pytest.mark.parametrize("field", ["remote_host", "remote_model"])
def test_an_answer_made_elsewhere_is_refused(field: str) -> None:
    assert failure(httpx.Response(200, json=answer(**{field: "x"}))) == "remote_model"


# --- What comes back ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (httpx.Response(404, json={"error": "marker"}), "status_404"),
        (httpx.Response(500, text="marker"), "status_500"),
        (httpx.Response(200, text="marker"), "bad_response"),
        (httpx.Response(200, content=b"\xff\xfe"), "bad_response"),
        (httpx.Response(200, text="[" * 100_000), "bad_response"),
        (httpx.Response(200, json=["marker"]), "bad_response"),
        (httpx.Response(200, json=answer(message=None)), "bad_response"),
        (httpx.Response(200, json=answer(None)), "bad_response"),
        (httpx.Response(200, json=answer(["x"])), "bad_response"),
        (httpx.Response(200, json=answer(done=False)), "incomplete"),
        (httpx.Response(200, json=answer(done="true")), "incomplete"),
        (httpx.Response(200, json=answer(done_reason="length")), "incomplete"),
        (httpx.Response(200, content=b"x" * (MAX_RESPONSE_BYTES + 1)), "too_large"),
    ],
)
def test_bad_answers_are_unavailable(response: httpx.Response, reason: str) -> None:
    assert failure(response) == reason


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (httpx.ConnectError, "connection"),
        (httpx.RemoteProtocolError, "connection"),
        (httpx.ConnectTimeout, "timeout"),
        (httpx.ReadTimeout, "timeout"),
    ],
)
def test_network_errors_are_unavailable(error: type[httpx.TransportError], reason: str) -> None:
    def fail(_request: httpx.Request) -> httpx.Response:
        raise error("marker detail")

    assert failure(fail) == reason


def test_an_answer_that_trickles_in_stops_at_the_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    sent: list[int] = []

    def trickle() -> Iterator[bytes]:
        for number in range(100):
            now[0] += 10  # each read is within httpx's own limit
            sent.append(number)
            yield b" "

    monkeypatch.setattr(ollama, "time", type("Clock", (), {"monotonic": lambda: now[0]}))
    assert failure(httpx.Response(200, content=trickle())) == "timeout"
    assert len(sent) == 3  # 30 s > 25 s


def test_time_limits() -> None:
    timeout = Server().provider()._client.timeout
    assert (timeout.read, timeout.connect) == (25.0, 2.0)


# --- Settings and a whole task -------------------------------------------------------------------


def configured(**changes: Any) -> Settings:
    return settings_for(Environment.PROD).model_copy(update=changes)


def test_from_settings_needs_a_model_and_active_providers() -> None:
    assert OllamaProvider.from_settings(configured()) is None
    assert OllamaProvider.from_settings(configured(ollama_text_model="")) is None
    named = {"ollama_text_model": "m", "ollama_vision_model": "v"}
    assert OllamaProvider.from_settings(configured(ai_providers_enabled=False, **named)) is None
    provider = OllamaProvider.from_settings(configured(**named))
    assert provider is not None
    assert (provider._text_model, provider._vision_model) == ("m", "v")
    provider.close()


@pytest.mark.usefixtures("emulator_env")
def test_the_test_profile_never_gets_a_real_provider() -> None:
    settings = settings_for(Environment.TEST).model_copy(update={"ollama_text_model": "m"})
    assert OllamaProvider.from_settings(settings) is None


def test_a_task_through_the_provider() -> None:
    verdict = {
        "hasSensitiveData": True,
        "isIdOrBankCard": False,
        "detectedItems": ["face"],
        "advice": "Blur the face.",
    }
    server = Server(httpx.Response(200, json=answer(json.dumps(verdict))))
    ai = routers(server.provider())
    result = check_photo(ai, b"jpeg")
    assert (result.model, result.detected_items) == ("vision-m", ("face",))
    assert result.source is not None
    assert ai.for_mode(AIMode.LOCAL_ONLY)._cloud is None


# --- Readiness (diagnostics) ----------------------------------------------------------------------


def tags(*names: object) -> httpx.Response:
    return httpx.Response(200, json={"models": [{"name": name} for name in names]})


def test_ready_when_every_configured_model_is_installed() -> None:
    server = Server(tags("text-m:latest", "vision-m:latest", "other:7b"))
    assert server.provider().ready() is True
    [request] = server.requests
    assert (request.method, request.url.path, request.content) == ("GET", "/api/tags", b"")
    assert request.extensions["timeout"]["read"] == ollama.READY_TIMEOUT_SECONDS


def test_ready_matches_tags_the_way_ollama_does() -> None:
    server = Server(tags("Qwen2.5:1.5b"))
    assert server.provider(text_model="qwen2.5:1.5b", vision_model=None).ready() is True
    assert server.provider(text_model="qwen2.5", vision_model=None).ready() is False
    assert Server(tags("qwen2.5:latest")).provider(text_model="qwen2.5", vision_model=None).ready()


def test_not_ready_when_a_configured_model_is_missing() -> None:
    assert Server(tags("text-m:latest")).provider().ready() is False
    assert Server(tags()).provider(vision_model=None).ready() is False


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(500, json={"error": "boom"}),
        httpx.Response(307, headers={"Location": "http://example.com/api/tags"}),
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json=["text-m:latest"]),
        httpx.Response(200, json={"models": None}),
        httpx.Response(200, json={"models": [{"model": "text-m:latest"}]}),
        httpx.Response(200, json={"models": [{"name": 7}]}),
        httpx.Response(200, content=b"x" * (MAX_RESPONSE_BYTES + 1)),
    ],
)
def test_not_ready_when_the_answer_is_unusable(reply: httpx.Response) -> None:
    assert Server(reply).provider().ready() is False


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadTimeout])
def test_not_ready_when_the_server_cannot_be_reached(error: type[httpx.TransportError]) -> None:
    def fail(_request: httpx.Request) -> httpx.Response:
        raise error("marker detail")

    assert Server(fail).provider().ready() is False
