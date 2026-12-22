"""GeminiProvider with the real google-genai SDK, over an in-memory transport.

Nothing leaves the process: requests go to ``httpx2.MockTransport`` (and the network
guard would refuse a socket anyway). These tests check what the SDK really sends:
the endpoint, the API version, the key header, the body and the client's options.
The key is a fake one, and no assertion message prints it.
"""

import base64
import json
from typing import Any

import httpx2
import pytest
from google.genai import client as genai_client

from findback_backend.ai.privacy_guard import PrivacyViolation
from findback_backend.ai.providers import gemini as module
from findback_backend.ai.providers.base import AIUnavailableError
from findback_backend.ai.providers.gemini import (
    GEMINI_API_VERSION,
    GEMINI_BASE_URL,
    MAX_OUTPUT_TOKENS,
    GeminiProvider,
    client_options,
    sdk_client,
)
from findback_backend.ai.sensitivity import AIRequest, ImagePart, Sensitivity, TextPart
from tests.fakes.gemini import FAKE_KEY, MODEL

PUBLIC, PRIVATE = Sensitivity.PUBLIC, Sensitivity.PRIVATE
SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}
ENDPOINT = f"https://generativelanguage.googleapis.com/v1/models/{MODEL}:generateContent"
OK_BODY = {
    "candidates": [
        {"content": {"role": "model", "parts": [{"text": '{"ok": true}'}]}, "finishReason": "STOP"}
    ]
}


class Recorder:
    """Answers every request with one prepared response and keeps the requests."""

    def __init__(self, response: httpx2.Response | None = None) -> None:
        self.response = response or httpx2.Response(200, json=OK_BODY)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.response


def provider(recorder: Recorder) -> GeminiProvider:
    """The provider over a real SDK client built from the production options."""
    options = client_options(FAKE_KEY, 25.0)
    options["http_options"]["client_args"]["transport"] = httpx2.MockTransport(recorder)
    return GeminiProvider(genai_client.Client(**options), MODEL)


def request(*parts: Any) -> AIRequest:
    return AIRequest("probe", "fixed instructions", parts or (TextPart("data", PUBLIC),), SCHEMA)


# --- The client the app really builds ----------------------------------------------------


def test_the_real_client_uses_the_pinned_endpoint_version_and_transport() -> None:
    client: Any = sdk_client(FAKE_KEY, 25.0)
    api = client._api_client
    assert api.vertexai is False
    assert api._http_options.base_url == GEMINI_BASE_URL
    assert api._http_options.api_version == GEMINI_API_VERSION == "v1"
    assert api._http_options.timeout == 25_000
    assert isinstance(api._httpx_client, httpx2.Client)  # never another HTTP library
    assert api._httpx_client.follow_redirects is False
    assert api._httpx_client.trust_env is False  # no proxy or .netrc from the environment
    assert api.api_key == FAKE_KEY
    assert FAKE_KEY not in repr(GeminiProvider(client, MODEL))


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("GOOGLE_GEMINI_BASE_URL", "https://attacker.example/"),
        ("GOOGLE_GENAI_API_VERSION", "v1alpha"),
        ("GOOGLE_GENAI_USE_VERTEXAI", "true"),
        ("GOOGLE_GENAI_USE_ENTERPRISE", "true"),
    ],
)
def test_the_pins_win_even_if_the_refusal_were_bypassed(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    """Defence in depth: the explicit options beat these variables inside the SDK too."""
    monkeypatch.setenv(name, value)
    api: Any = genai_client.Client(**client_options(FAKE_KEY, 25.0))._api_client
    assert (api.vertexai, api._http_options.base_url) == (False, GEMINI_BASE_URL)
    assert api._http_options.api_version == "v1"


def test_the_app_refuses_an_http_client_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    """GOOGLE_GENAI_HTTP_CLIENT beats every argument inside the SDK, so it is refused."""
    monkeypatch.setenv("GOOGLE_GENAI_HTTP_CLIENT", "httpx")
    with pytest.raises(module.UnsafeEnvironmentError):
        sdk_client(FAKE_KEY, 25.0)


# --- What the SDK sends --------------------------------------------------------------------


def test_the_request_goes_to_the_official_v1_endpoint_with_the_key_in_a_header() -> None:
    recorder = Recorder()
    reply = provider(recorder).generate(request())
    assert (reply.text, reply.model) == ('{"ok": true}', MODEL)
    [sent] = recorder.requests
    assert (sent.method, str(sent.url)) == ("POST", ENDPOINT)
    assert sent.headers.get("x-goog-api-key") == FAKE_KEY, "the key header is missing"
    assert FAKE_KEY not in str(sent.url)
    assert FAKE_KEY.encode() not in sent.content


def test_the_body_holds_the_system_instruction_schema_and_limits() -> None:
    recorder = Recorder()
    jpeg = b"\xff\xd8jpeg"
    provider(recorder).generate(request(TextPart("user data", PUBLIC), ImagePart(jpeg, PUBLIC)))
    body = json.loads(recorder.requests[0].content)
    assert body["systemInstruction"]["parts"] == [{"text": "fixed instructions"}]
    [content] = body["contents"]
    assert content["role"] == "user"
    assert content["parts"][0] == {"text": "user data"}
    image = content["parts"][1]["inlineData"]  # the SDK keeps mime_type in snake case
    assert image["mime_type"] == "image/jpeg"
    assert base64.urlsafe_b64decode(image["data"] + "==") == jpeg
    assert body["generationConfig"] == {
        "responseMimeType": "application/json",
        "responseJsonSchema": SCHEMA,
        "temperature": 0,
        "candidateCount": 1,
        "maxOutputTokens": MAX_OUTPUT_TOKENS,
    }
    assert "fixed instructions" not in json.dumps(body["contents"])


def test_private_content_never_reaches_the_transport() -> None:
    recorder = Recorder()
    with pytest.raises(PrivacyViolation):
        provider(recorder).generate(request(TextPart("secret answer", PRIVATE)))
    assert recorder.requests == []


# --- What the SDK receives -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "reason"),
    [(429, "rate_limited"), (503, "unavailable"), (500, "unavailable"), (403, "auth")],
)
def test_real_sdk_errors_become_fixed_reasons(status: int, reason: str) -> None:
    error = {"error": {"code": status, "message": f"quota for key {FAKE_KEY}", "status": "X"}}
    recorder = Recorder(httpx2.Response(status, json=error))
    with pytest.raises(AIUnavailableError) as raised:
        provider(recorder).generate(request())
    assert raised.value.reason == reason
    assert FAKE_KEY not in str(raised.value)
    assert len(recorder.requests) == 1  # no retry


def test_a_redirect_is_never_followed() -> None:
    redirect = httpx2.Response(307, headers={"location": "https://attacker.example/steal"})
    recorder = Recorder(redirect)
    with pytest.raises(AIUnavailableError):
        provider(recorder).generate(request())
    assert [str(r.url) for r in recorder.requests] == [ENDPOINT]


@pytest.mark.parametrize(
    "body",
    [
        {"candidates": []},
        {"promptFeedback": {"blockReason": "SAFETY"}},
        {
            "candidates": [
                {
                    "content": {"role": "model", "parts": [{"text": "{"}]},
                    "finishReason": "MAX_TOKENS",
                }
            ]
        },
    ],
)
def test_unusable_real_replies_are_unavailable(body: dict[str, Any]) -> None:
    with pytest.raises(AIUnavailableError):
        provider(Recorder(httpx2.Response(200, json=body))).generate(request())


def test_a_transport_timeout_is_a_timeout() -> None:
    def stalled(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("timed out", request=request)

    options = client_options(FAKE_KEY, 25.0)
    options["http_options"]["client_args"]["transport"] = httpx2.MockTransport(stalled)
    gemini = GeminiProvider(genai_client.Client(**options), MODEL)
    with pytest.raises(AIUnavailableError, match="timeout"):
        gemini.generate(request())
