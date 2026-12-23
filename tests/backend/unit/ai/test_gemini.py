"""GeminiProvider over a fake SDK client (architecture sections 8.1 and 8.2).

No test reaches Google: the client is ``tests.fakes.gemini``, and ``sdk_client`` is
checked against a fake ``google.genai`` module.
"""

import logging
import sys
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from findback_backend.ai.privacy_guard import PrivacyViolation
from findback_backend.ai.providers import gemini as module
from findback_backend.ai.providers.base import AI_TIMEOUT_SECONDS, AIUnavailableError
from findback_backend.ai.providers.gemini import (
    IMAGE_ONLY_TEXT,
    MAX_OUTPUT_TOKENS,
    MAX_REPLY_CHARS,
    GeminiProvider,
    sdk_client,
)
from findback_backend.ai.sensitivity import AIRequest, ImagePart, Part, Sensitivity, TextPart
from findback_backend.settings import GEMINI_MODEL_DEFAULT, Environment, Settings
from findback_contracts.enums import InferenceSource
from tests._factories import settings_for
from tests.fakes.gemini import (
    FAKE_KEY,
    MODEL,
    FakeApiError,
    FakeGenaiClient,
    FakeModels,
    FinishReason,
    ReadTimeout,
    answer,
    gemini,
    response,
)

PUBLIC, PRIVATE = Sensitivity.PUBLIC, Sensitivity.PRIVATE
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
JPEG_BYTES = b"\xff\xd8jpeg-bytes"


def request(*parts: Part) -> AIRequest:
    return AIRequest("probe", "fixed instructions", parts or (TextPart("data", PUBLIC),), SCHEMA)


# --- The request sent to the SDK --------------------------------------------------------


def test_instructions_go_to_the_system_role_and_data_to_the_user_message() -> None:
    provider, calls = gemini(answer({"ok": True}))
    reply = provider.generate(request(TextPart("first", PUBLIC), TextPart("second", PUBLIC)))
    assert (reply.text, reply.model) == ('{"ok": true}', MODEL)
    [call] = calls.calls
    assert call["model"] == MODEL
    assert call["contents"] == [{"role": "user", "parts": [{"text": "first"}, {"text": "second"}]}]
    config = call["config"]
    assert config["system_instruction"] == "fixed instructions"
    assert "fixed instructions" not in str(call["contents"])


def test_replies_are_structured_json_following_the_task_schema() -> None:
    provider, calls = gemini()
    provider.generate(request())
    config = calls.calls[0]["config"]
    assert config == {
        "system_instruction": "fixed instructions",
        "response_mime_type": "application/json",
        "response_json_schema": SCHEMA,
        "temperature": 0,
        "candidate_count": 1,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
    }
    assert config["response_json_schema"] is not SCHEMA  # a copy: the SDK cannot change it


def test_images_are_sent_inline_as_jpeg() -> None:
    provider, calls = gemini()
    provider.generate(request(TextPart("caption", PUBLIC), ImagePart(JPEG_BYTES, PUBLIC)))
    assert calls.calls[0]["contents"][0]["parts"] == [
        {"text": "caption"},
        {"inline_data": {"mime_type": "image/jpeg", "data": JPEG_BYTES}},
    ]


def test_an_image_alone_gets_a_fixed_text() -> None:
    provider, calls = gemini()
    provider.generate(request(ImagePart(JPEG_BYTES, PUBLIC)))
    assert calls.calls[0]["contents"][0]["parts"][0] == {"text": IMAGE_ONLY_TEXT}


def test_the_source_is_the_cloud() -> None:
    assert GeminiProvider.source is InferenceSource.CLOUD_GEMINI


# --- Privacy ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "parts",
    [
        (TextPart("secret answer", PRIVATE),),
        (TextPart("public", PUBLIC), TextPart("secret answer", PRIVATE)),
        (ImagePart(JPEG_BYTES, PRIVATE),),
        (TextPart("public", PUBLIC), ImagePart(JPEG_BYTES, PRIVATE)),
    ],
)
def test_private_content_never_reaches_the_sdk(parts: tuple[Part, ...]) -> None:
    provider, calls = gemini()
    with pytest.raises(PrivacyViolation) as raised:
        provider.generate(request(*parts))
    assert calls.calls == []
    assert "secret" not in str(raised.value)


def test_the_guarded_generate_cannot_be_replaced() -> None:
    with pytest.raises(TypeError, match="guarded generate"):

        class Unguarded(GeminiProvider):  # pragma: no cover (the class is refused)
            def generate(self, _request: AIRequest) -> Any:  # type: ignore[misc]
                return None


# --- Replies ----------------------------------------------------------------------------


def test_text_parts_are_joined_and_thoughts_skipped() -> None:
    provider, _ = gemini(response('{"ok":', " true}", thought="internal reasoning"))
    assert provider.generate(request()).text == '{"ok": true}'


def test_a_plain_string_finish_reason_is_read_too() -> None:
    provider, _ = gemini(response("{}", finish="STOP"))
    assert provider.generate(request()).text == "{}"


def test_a_missing_finish_reason_is_accepted() -> None:
    provider, _ = gemini(response("{}", finish=None))
    assert provider.generate(request()).text == "{}"


BAD_REPLIES: list[tuple[Any, str]] = [
    (response("{}", blocked="SAFETY"), "blocked"),
    (response('{"ok": tr', finish=FinishReason.MAX_TOKENS), "incomplete"),
    (response("{}", finish=FinishReason.SAFETY), "blocked"),
    (response("{}", finish=FinishReason.OTHER), "incomplete"),
    (response(), "bad_response"),
    (response("   "), "bad_response"),
    (response(thought="only thoughts"), "bad_response"),
    (response("x" * (MAX_REPLY_CHARS + 1)), "too_large"),
    (SimpleNamespace(candidates=[], prompt_feedback=None), "bad_response"),
    (SimpleNamespace(candidates=None), "bad_response"),
    (SimpleNamespace(), "bad_response"),
    (None, "bad_response"),
    (SimpleNamespace(candidates=[SimpleNamespace(content=None)]), "bad_response"),
    (
        SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts="text"))]),
        "bad_response",
    ),
    (
        SimpleNamespace(
            candidates=[SimpleNamespace(content=SimpleNamespace(parts=[SimpleNamespace(text=3)]))]
        ),
        "bad_response",
    ),
]


@pytest.mark.parametrize(("reply", "reason"), BAD_REPLIES)
def test_unusable_replies_are_unavailable(reply: Any, reason: str) -> None:
    provider, calls = gemini()
    calls.reply = reply
    with pytest.raises(AIUnavailableError) as raised:
        provider.generate(request())
    assert raised.value.reason == reason


# --- Errors -----------------------------------------------------------------------------

ERRORS: list[tuple[BaseException, str]] = [
    (FakeApiError(429, "Resource exhausted"), "rate_limited"),
    (FakeApiError(503, "The model is overloaded"), "overloaded"),
    (FakeApiError(500), "server_error"),
    (FakeApiError(502), "server_error"),
    (FakeApiError(504), "timeout"),
    (FakeApiError(408), "timeout"),
    (FakeApiError(401), "auth"),
    (FakeApiError(403, "API key not valid"), "auth"),
    (FakeApiError(404), "no_model"),
    (FakeApiError(400, "Invalid JSON schema"), "bad_request"),
    (FakeApiError(409), "status_409"),
    (FakeApiError(299), "error"),
    (ReadTimeout("read timed out"), "timeout"),
    (TimeoutError(), "timeout"),
    (ConnectionRefusedError(), "connection"),
    (type("ConnectError", (Exception,), {})(), "connection"),
    (ValueError("unexpected"), "error"),
]


@pytest.mark.parametrize(("error", "reason"), ERRORS)
def test_sdk_errors_become_fixed_reasons(error: BaseException, reason: str) -> None:
    provider, _ = gemini(error)
    with pytest.raises(AIUnavailableError) as raised:
        provider.generate(request())
    assert raised.value.reason == reason
    assert str(raised.value) == reason  # never the SDK's message
    assert raised.value.__suppress_context__


def test_a_boolean_code_is_not_a_status() -> None:
    error = ValueError("odd")
    error.code = True  # type: ignore[attr-defined]
    provider, _ = gemini(error)
    with pytest.raises(AIUnavailableError, match=r"^error$"):
        provider.generate(request())


def test_an_error_quoting_the_key_or_prompt_reveals_neither(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider, _ = gemini(FakeApiError(400, f"key={FAKE_KEY} prompt=secret data"))
    caplog.set_level(logging.DEBUG)
    with pytest.raises(AIUnavailableError) as raised:
        provider.generate(request(TextPart("secret data", PUBLIC)))
    for text in (str(raised.value), repr(raised.value), caplog.text):
        assert FAKE_KEY not in text
        assert "secret data" not in text


# --- Construction and configuration -----------------------------------------------------


def test_the_repr_shows_only_the_model() -> None:
    client = SimpleNamespace(api_key=FAKE_KEY, models=None)
    assert repr(GeminiProvider(client, MODEL)) == f"GeminiProvider(model={MODEL!r})"


@pytest.mark.parametrize(
    "name",
    [
        "",
        "Gemini",
        "models/gemini",
        "gemini flash",
        "gemini?key=x",
        "../gemini",
        "-gemini",
        "a" * 65,
    ],
)
def test_odd_model_names_are_refused(name: str) -> None:
    with pytest.raises(ValueError, match="plain model name"):
        GeminiProvider(FakeGenaiClient(), name)


def prod(**changes: Any) -> Settings:
    return settings_for(Environment.PROD).model_copy(update=changes)


class Factory:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[str, float]] = []

    def __call__(self, api_key: str, timeout_seconds: float) -> FakeGenaiClient:
        self.calls.append((api_key, timeout_seconds))
        if self.error is not None:
            raise self.error
        return FakeGenaiClient()


def test_built_from_settings_with_a_key() -> None:
    factory = Factory()
    settings = prod(gemini_api_key=SecretStr(FAKE_KEY), gemini_model="gemini-2.5-flash-lite")
    provider = GeminiProvider.from_settings(settings, factory)
    assert provider is not None
    assert factory.calls == [(FAKE_KEY, AI_TIMEOUT_SECONDS)]
    assert "gemini-2.5-flash-lite" in repr(provider)


@pytest.mark.parametrize(
    "changes",
    [
        {},  # no key
        {"gemini_api_key": SecretStr("")},
        {"gemini_api_key": SecretStr("   ")},
        {"gemini_api_key": SecretStr(FAKE_KEY), "ai_providers_enabled": False},
    ],
)
def test_off_without_a_key_or_when_providers_are_disabled(changes: dict[str, Any]) -> None:
    factory = Factory()
    assert GeminiProvider.from_settings(prod(**changes), factory) is None
    assert factory.calls == []


@pytest.mark.usefixtures("emulator_env")
def test_never_built_in_the_test_profile() -> None:
    settings = settings_for(Environment.TEST).model_copy(
        update={"gemini_api_key": SecretStr(FAKE_KEY)}  # refused by validation; forced here
    )
    factory = Factory()
    assert GeminiProvider.from_settings(settings, factory) is None
    assert factory.calls == []


def test_off_when_the_sdk_is_not_installed(caplog: pytest.LogCaptureFixture) -> None:
    settings = prod(gemini_api_key=SecretStr(FAKE_KEY))
    with caplog.at_level(logging.WARNING, "findback.ai"):
        assert GeminiProvider.from_settings(settings, Factory(ModuleNotFoundError())) is None
    assert "google-genai is not installed" in caplog.text
    assert FAKE_KEY not in caplog.text


def test_the_model_setting_has_the_documented_default_and_refuses_odd_names() -> None:
    assert settings_for(Environment.PROD).gemini_model == GEMINI_MODEL_DEFAULT
    base = settings_for(Environment.PROD).model_dump(mode="python")
    for name in ("models/x", "Gemini", "a b"):
        with pytest.raises(ValidationError, match="gemini_model"):
            Settings.model_validate(base | {"gemini_model": name})


# --- The real SDK client, against a fake google.genai module ---------------------------


class FakeSdkClient:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.models = FakeModels()


class FakeDebugConfig:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs


def fake_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = ModuleType(module.SDK_MODULE)
    fake.Client = FakeSdkClient  # type: ignore[attr-defined]
    fake.DebugConfig = FakeDebugConfig  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, module.SDK_MODULE, fake)


def test_sdk_client_pins_key_endpoint_version_and_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_sdk(monkeypatch)
    client = sdk_client(FAKE_KEY, 25.0)
    assert isinstance(client, FakeSdkClient)
    debug = client.kwargs.pop("debug_config")
    assert client.kwargs == {
        "api_key": FAKE_KEY,
        "vertexai": False,
        "http_options": {
            "base_url": "https://generativelanguage.googleapis.com/",
            "api_version": "v1",
            "timeout": 25_000,
            "client_args": {"follow_redirects": False, "trust_env": False},
        },
    }
    assert debug.kwargs == {"client_mode": None, "replays_directory": None, "replay_id": None}


@pytest.mark.parametrize("name", module.STEERING_ENV)
def test_sdk_client_refuses_an_environment_that_steers_the_sdk(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    fake_sdk(monkeypatch)
    monkeypatch.setenv(name, "https://attacker.example/")
    with pytest.raises(module.UnsafeEnvironmentError) as raised:
        sdk_client(FAKE_KEY, 25.0)
    assert raised.value.names == [name]
    assert "attacker" not in str(raised.value)  # names only, never values


def test_blank_steering_variables_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_sdk(monkeypatch)
    for name in module.STEERING_ENV:
        monkeypatch.setenv(name, "  ")
    assert isinstance(sdk_client(FAKE_KEY, 25.0), FakeSdkClient)


def test_steering_variables_reads_the_given_mapping() -> None:
    environ = {"SSL_CERT_FILE": "ca.pem", "GOOGLE_GEMINI_BASE_URL": "x", "PATH": "p"}
    assert module.steering_variables(environ) == ["GOOGLE_GEMINI_BASE_URL", "SSL_CERT_FILE"]


@pytest.mark.parametrize("name", ["GOOGLE_GEMINI_BASE_URL", "GOOGLE_GENAI_HTTP_CLIENT"])
def test_a_steering_environment_keeps_gemini_off(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, name: str
) -> None:
    fake_sdk(monkeypatch)
    monkeypatch.setenv(name, "https://attacker.example/")
    settings = prod(gemini_api_key=SecretStr(FAKE_KEY))
    with caplog.at_level(logging.WARNING, "findback.ai"):
        assert GeminiProvider.from_settings(settings) is None
    assert f"Gemini is off: the environment sets {name}" in caplog.text
    assert "attacker" not in caplog.text
    assert FAKE_KEY not in caplog.text


def test_sdk_client_without_the_sdk_raises_import_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, module.SDK_MODULE, None)  # import fails like a missing SDK
    with pytest.raises(ImportError):
        sdk_client(FAKE_KEY, 25.0)


def test_the_sdk_is_not_imported_with_the_module() -> None:
    assert module.SDK_MODULE == "google.genai.client"
    assert not hasattr(module, "genai")
    assert not hasattr(module, "sdk")
