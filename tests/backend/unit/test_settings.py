"""Environment profiles and startup safety checks (architecture sections 4 and 8.1)."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from findback_backend.settings import (
    SESSION_TTL_DEFAULT_SECONDS,
    SESSION_TTL_MAX_SECONDS,
    SESSION_TTL_MIN_SECONDS,
    TEST_PROJECT_ID,
    Environment,
    Settings,
    load_settings,
)

REAL_PROJECT_ID = "findback-campus-prod"
EMULATOR_HOSTS = {
    "firestore_emulator_host": "127.0.0.1:8080",
    "firebase_auth_emulator_host": "127.0.0.1:9099",
}
PROD_BASE: dict[str, Any] = {
    "env": "prod",
    "firebase_project_id": REAL_PROJECT_ID,
    "frontend_origin": "https://findback.example.edu",
    "backend_public_url": "https://api.findback.example.edu",
    "firebase_web_api_key": "web-api-key-value",
    "token_signing_key": "test-signing-key-0123456789abcdefghij",
    "google_oauth_client_id": "client-id.apps.googleusercontent.com",
    "google_oauth_client_secret": "client-secret-value",
}


def build(**values: Any) -> Settings:
    """Validate explicit values only (no environment or .env sources)."""
    return Settings.model_validate(values)


def emulator_settings(env: str = "test", **overrides: Any) -> Settings:
    project = TEST_PROJECT_ID if env == "test" else "demo-findback-dev"
    # Overrides are merged last, so a test can replace any default (including the project ID).
    defaults = {"env": env, "firebase_project_id": project} | EMULATOR_HOSTS
    return build(**(defaults | overrides))


def prod_settings(**overrides: Any) -> Settings:
    return build(**(PROD_BASE | overrides))


def preview_settings(**overrides: Any) -> Settings:
    defaults = {
        "env": "preview",
        "firebase_project_id": REAL_PROJECT_ID,
        "firebase_web_api_key": "web-api-key-value",
    }
    return build(**(defaults | overrides))


def assert_refused(match: str, factory: Any, **kwargs: Any) -> None:
    with pytest.raises(ValidationError, match=match):
        factory(**kwargs)


# --- Valid profiles ------------------------------------------------------------------


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize("env", ["dev", "test"])
def test_emulator_profiles_accept_safe_configuration(env: str) -> None:
    settings = emulator_settings(env)
    assert settings.env is Environment(env)
    assert settings.uses_emulators


def test_prod_profile_accepts_safe_configuration() -> None:
    settings = prod_settings()
    assert settings.env is Environment.PROD
    assert not settings.uses_emulators


@pytest.mark.usefixtures("emulator_env")
def test_derived_properties_dev() -> None:
    settings = emulator_settings("dev")
    assert settings.cookie_secure is False
    assert settings.session_cookie_name == "findback_session"
    assert settings.dev_routes_enabled
    assert settings.diagnostics_enabled
    assert settings.api_docs_enabled
    assert settings.allowed_origins == ("http://localhost:8501",)
    assert settings.ai_providers_active
    assert settings.session_ttl_seconds == SESSION_TTL_DEFAULT_SECONDS


@pytest.mark.usefixtures("emulator_env")
def test_derived_properties_test() -> None:
    settings = emulator_settings("test")
    assert settings.cookie_secure is False
    assert settings.dev_routes_enabled
    assert settings.ai_providers_active is False  # test never uses real AI providers


def test_derived_properties_prod() -> None:
    settings = prod_settings()
    assert settings.cookie_secure is True
    assert settings.session_cookie_name == "__Host-findback_session"
    assert not settings.dev_routes_enabled
    assert not settings.diagnostics_enabled
    assert not settings.api_docs_enabled
    assert settings.allowed_origins == ("https://findback.example.edu",)


def test_settings_are_immutable() -> None:
    settings = prod_settings()
    with pytest.raises(ValidationError):
        settings.env = Environment.DEV  # type: ignore[misc]


def test_secrets_are_not_shown_in_repr() -> None:
    settings = prod_settings(gemini_api_key="gemini-secret-value")
    text = repr(settings) + str(settings.model_dump())
    assert "client-secret-value" not in text
    assert "gemini-secret-value" not in text
    assert "web-api-key-value" not in text


@pytest.mark.parametrize(
    "broken",
    [
        {"frontend_origin": "http://findback.example.edu"},  # the startup check refuses
        {"session_ttl_seconds": "not-a-number"},  # a field fails on its own
        {"unknown_setting": "x"},  # extra="forbid"
    ],
)
def test_a_refused_configuration_never_shows_secret_values(broken: dict[str, Any]) -> None:
    """The refusal is printed at startup, so it must name problems, never input values."""
    secrets = {"gemini_api_key": "gemini-secret-value"}
    with pytest.raises(ValidationError) as refused:
        prod_settings(**(secrets | broken))
    text = str(refused.value)  # what the traceback prints when the backend refuses to start
    for value in ("gemini-secret-value", "client-secret-value", "web-api-key-value"):
        assert value not in text
    assert "test-signing-key" not in text
    assert "input_value" not in text


# --- Preview: a real project, on this computer only --------------------------------------


def test_preview_uses_the_real_project_without_any_development_route() -> None:
    settings = preview_settings()
    assert settings.env is Environment.PREVIEW
    assert not settings.uses_emulators
    assert not settings.dev_routes_enabled
    assert not settings.diagnostics_enabled
    assert not settings.api_docs_enabled
    assert settings.effective_firebase_web_api_key == "web-api-key-value"
    assert settings.ai_providers_active


def test_preview_works_on_http_localhost_with_the_plain_cookie() -> None:
    settings = preview_settings()
    assert settings.allowed_origins == ("http://localhost:8501",)
    assert settings.effective_backend_public_url == "http://localhost:8000"
    assert settings.cookie_secure is False
    assert settings.session_cookie_name == "findback_session"
    assert len(settings.effective_token_signing_key) >= 32  # random, one per process


@pytest.mark.parametrize("field", ["frontend_origin", "backend_public_url"])
@pytest.mark.parametrize("scheme", ["http", "https"])
def test_preview_never_leaves_this_computer(field: str, scheme: str) -> None:
    preview_settings(**{field: f"{scheme}://127.0.0.1:9000"})
    assert_refused(
        "preview .* must be a loopback address",
        preview_settings,
        **{field: f"{scheme}://findback.example.edu"},
    )


def test_preview_refuses_a_demo_project_and_a_missing_key() -> None:
    assert_refused("preview must not use a 'demo-", preview_settings, firebase_project_id="demo-x1")
    assert_refused("preview requires FINDBACK_FIREBASE_WEB_API_KEY", build, env="preview",
                   firebase_project_id=REAL_PROJECT_ID)  # fmt: skip
    assert_refused("preview requires both", preview_settings, google_oauth_client_id="only-the-id")


@pytest.mark.usefixtures("emulator_env")
def test_preview_refuses_emulators() -> None:
    assert_refused("preview must not have emulator configuration", preview_settings)


# --- Development / test refusals -----------------------------------------------------


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize("env", ["dev", "test"])
def test_emulator_profiles_refuse_real_project(env: str) -> None:
    assert_refused(
        "requires a 'demo-\\*' project ID",
        emulator_settings,
        env=env,
        firebase_project_id=REAL_PROJECT_ID,
    )


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize("missing", ["firestore_emulator_host", "firebase_auth_emulator_host"])
def test_emulator_profiles_require_both_emulators(missing: str) -> None:
    assert_refused("requires FIRE", emulator_settings, env="dev", **{missing: None})


@pytest.mark.usefixtures("emulator_env")
def test_emulator_host_must_be_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "10.0.0.5:8080")
    assert_refused(
        "must point to a loopback address",
        emulator_settings,
        env="dev",
        firestore_emulator_host="10.0.0.5:8080",
    )


@pytest.mark.usefixtures("emulator_env")
def test_emulator_host_must_have_a_port() -> None:
    assert_refused(
        "expected host:port", emulator_settings, env="dev", firestore_emulator_host="localhost"
    )


def test_emulator_hosts_must_be_in_process_environment() -> None:
    # Values given only to the settings (for example via .env) would be ignored by the
    # Firebase Admin SDK, which reads os.environ. This must be refused.
    assert_refused("must be set in the process environment", emulator_settings, env="dev")


@pytest.mark.usefixtures("emulator_env")
def test_process_environment_must_match_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:9999")
    assert_refused("must be set in the process environment", emulator_settings, env="dev")


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize("env", ["dev", "test"])
def test_emulator_profiles_refuse_oauth_credentials(env: str) -> None:
    assert_refused(
        "must not contain Google OAuth",
        emulator_settings,
        env=env,
        google_oauth_client_id="x.apps.googleusercontent.com",
    )


@pytest.mark.usefixtures("emulator_env")
def test_test_profile_refuses_gemini_key() -> None:
    assert_refused(
        "never hold a Gemini API key", emulator_settings, env="test", gemini_api_key="anything"
    )


@pytest.mark.usefixtures("emulator_env")
def test_test_profile_refuses_real_ai_providers() -> None:
    assert_refused(
        "must not enable real AI providers",
        emulator_settings,
        env="test",
        ai_providers_enabled=True,
    )


# --- Production refusals -------------------------------------------------------------


def test_prod_refuses_demo_project() -> None:
    assert_refused(
        "must not use a 'demo-\\*' project", prod_settings, firebase_project_id="demo-findback"
    )


@pytest.mark.parametrize(
    "var",
    [
        "FIRESTORE_EMULATOR_HOST",
        "FIREBASE_AUTH_EMULATOR_HOST",
        "FIREBASE_STORAGE_EMULATOR_HOST",
        "FIREBASE_DATABASE_EMULATOR_HOST",
        "FIREBASE_EMULATOR_HUB",
    ],
)
def test_prod_refuses_any_emulator_variable_in_environment(
    monkeypatch: pytest.MonkeyPatch, var: str
) -> None:
    monkeypatch.setenv(var, "127.0.0.1:8080")
    assert_refused("must not have emulator configuration", prod_settings)


def test_prod_refuses_emulator_settings_fields() -> None:
    assert_refused(
        "must not have emulator configuration",
        prod_settings,
        firestore_emulator_host="127.0.0.1:8080",
    )


def test_prod_requires_frontend_origin() -> None:
    assert_refused("requires FINDBACK_FRONTEND_ORIGIN", prod_settings, frontend_origin=None)


def test_prod_requires_https_origin() -> None:
    assert_refused("must use https", prod_settings, frontend_origin="http://findback.example.edu")


def test_prod_refuses_loopback_origin() -> None:
    assert_refused("must not be a loopback", prod_settings, frontend_origin="https://localhost")


@pytest.mark.parametrize("missing", ["google_oauth_client_id", "google_oauth_client_secret"])
def test_prod_refuses_half_a_google_client(missing: str) -> None:
    assert_refused("OAuth client", prod_settings, **{missing: None})


def test_prod_works_with_email_accounts_only() -> None:
    settings = prod_settings(google_oauth_client_id=None, google_oauth_client_secret=None)
    assert settings.google_oauth_client_id is None


# --- P6-6: backend public URL and Firebase Web API key -------------------------------


def test_prod_requires_backend_public_url() -> None:
    assert_refused("requires FINDBACK_BACKEND_PUBLIC_URL", prod_settings, backend_public_url=None)


def test_prod_backend_public_url_must_use_https() -> None:
    assert_refused(
        "backend public URL must use https",
        prod_settings,
        backend_public_url="http://api.findback.example.edu",
    )


def test_prod_backend_public_url_must_not_be_loopback() -> None:
    assert_refused(
        "backend public URL must not be a loopback",
        prod_settings,
        backend_public_url="https://127.0.0.1:8000",
    )


@pytest.mark.parametrize("key", [None, ""])
def test_prod_requires_firebase_web_api_key(key: str | None) -> None:
    assert_refused(
        "requires FINDBACK_FIREBASE_WEB_API_KEY", prod_settings, firebase_web_api_key=key
    )


@pytest.mark.parametrize(
    "url", ["https://api.findback.example.edu/v1", "api.findback.example.edu", "ftp://x.example"]
)
def test_backend_public_url_format(url: str) -> None:
    assert_refused("origin must be", prod_settings, backend_public_url=url)


def test_prod_uses_the_configured_backend_url_and_key() -> None:
    settings = prod_settings(backend_public_url="https://api.findback.example.edu/")
    assert settings.effective_backend_public_url == "https://api.findback.example.edu"
    assert settings.effective_firebase_web_api_key == "web-api-key-value"


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize("env", ["dev", "test"])
def test_emulator_profiles_default_backend_url_and_key(env: str) -> None:
    settings = emulator_settings(env)
    assert settings.effective_backend_public_url == "http://localhost:8000"
    assert settings.effective_firebase_web_api_key == "demo-api-key"


# --- P6-4 / D7-1: token signing key -------------------------------------------------

SHORT_KEY = "k" * 31


def test_prod_requires_token_signing_key() -> None:
    assert_refused("requires FINDBACK_TOKEN_SIGNING_KEY", prod_settings, token_signing_key=None)


@pytest.mark.parametrize(
    "key",
    [
        "",
        SHORT_KEY,
        # 10 two-byte characters: 20 UTF-8 bytes.
        "\u00e9" * 10,
    ],
)
def test_signing_key_shorter_than_32_utf8_bytes_is_refused(key: str) -> None:
    with pytest.raises(ValidationError) as caught:
        prod_settings(token_signing_key=key)
    message = str(caught.value)
    assert "FINDBACK_TOKEN_SIGNING_KEY must be at least 32 bytes" in message
    if key:
        assert key not in message  # the refusal never echoes the key


def test_signing_key_length_is_counted_in_utf8_bytes() -> None:
    key = "\u00e9" * 16  # 16 characters, 32 bytes
    assert prod_settings(token_signing_key=key).effective_token_signing_key == key.encode()


@pytest.mark.usefixtures("emulator_env")
def test_short_signing_key_is_refused_in_emulator_profiles_too() -> None:
    assert_refused("at least 32 bytes", emulator_settings, token_signing_key=SHORT_KEY)


def test_prod_uses_the_configured_signing_key() -> None:
    key = "p" * 40
    settings = prod_settings(token_signing_key=key)
    assert settings.effective_token_signing_key == key.encode()
    assert key not in repr(settings)
    assert key not in str(settings.model_dump())


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize("env", ["dev", "test"])
def test_emulator_profiles_use_a_random_key_per_settings_object(env: str) -> None:
    first, second = emulator_settings(env), emulator_settings(env)
    assert len(first.effective_token_signing_key) == 32
    assert first.effective_token_signing_key == first.effective_token_signing_key
    assert first.effective_token_signing_key != second.effective_token_signing_key


@pytest.mark.usefixtures("emulator_env")
def test_emulator_profiles_use_a_configured_key() -> None:
    settings = emulator_settings(token_signing_key="d" * 32)
    assert settings.effective_token_signing_key == b"d" * 32


def test_all_problems_are_reported_together(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    with pytest.raises(ValidationError) as caught:
        prod_settings(firebase_project_id="demo-findback", frontend_origin=None)
    message = str(caught.value)
    for fragment in ("demo-", "emulator configuration", "FINDBACK_FRONTEND_ORIGIN"):
        assert fragment in message


# --- Daily cloud AI cap (Phase 8) ------------------------------------------------------


def test_the_daily_gemini_cap_has_a_default_and_can_be_zero() -> None:
    assert prod_settings().gemini_daily_cap == 200
    assert prod_settings(gemini_daily_cap=0).gemini_daily_cap == 0
    assert_refused("gemini_daily_cap", prod_settings, gemini_daily_cap=-1)


# --- Ollama loopback rule (section 8.1) ----------------------------------------------


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:11434", "http://localhost:11434", "http://[::1]:11434"]
)
def test_ollama_loopback_is_accepted(url: str) -> None:
    assert prod_settings(ollama_base_url=url).ollama_base_url == url


def test_ollama_private_network_requires_flag() -> None:
    assert_refused(
        "requires FINDBACK_OLLAMA_ALLOW_PRIVATE_NETWORK",
        prod_settings,
        ollama_base_url="http://192.168.1.20:11434",
    )
    allowed = prod_settings(
        ollama_base_url="http://192.168.1.20:11434", ollama_allow_private_network=True
    )
    assert allowed.ollama_allow_private_network


@pytest.mark.parametrize("flag", [False, True])
def test_ollama_public_address_is_always_refused(flag: bool) -> None:
    assert_refused(
        "never be reached over a public address",
        prod_settings,
        ollama_base_url="http://8.8.8.8:11434",
        ollama_allow_private_network=flag,
    )


@pytest.mark.parametrize("flag", [False, True])
@pytest.mark.parametrize(
    "host", ["169.254.169.254", "0.0.0.1", "100.64.0.1", "192.0.2.1", "[fe80::1]", "[::]"]
)
def test_ollama_special_addresses_are_always_refused(host: str, flag: bool) -> None:
    """``is_private`` would accept most of these, the cloud metadata address included."""
    assert_refused(
        "never be reached",
        prod_settings,
        ollama_base_url=f"http://{host}:11434",
        ollama_allow_private_network=flag,
    )


@pytest.mark.parametrize("host", ["10.1.2.3", "172.31.0.1", "192.168.1.20", "[fd00::1]"])
def test_ollama_private_addresses_are_accepted_with_the_flag(host: str) -> None:
    url = f"http://{host}:11434"
    allowed = prod_settings(ollama_base_url=url, ollama_allow_private_network=True)
    assert allowed.ollama_base_url == url


@pytest.mark.parametrize(
    "url",
    [
        "http://user:hidden-pass@127.0.0.1:11434",
        "http://127.0.0.1:11434/hidden-pass",
        "http://127.0.0.1:11434?x=hidden-pass",
        "http://127.0.0.1:11434#hidden-pass",
        "http://127.0.0.1:hidden-pass",
        "http://[hidden-pass",
        "hidden-pass",
    ],
)
def test_ollama_url_is_only_an_address_and_never_repeated_in_our_message(url: str) -> None:
    with pytest.raises(ValidationError) as caught:
        prod_settings(ollama_base_url=url)
    (error,) = caught.value.errors()
    assert "Ollama URL must be" in error["msg"]
    assert "hidden-pass" not in error["msg"]


def test_ollama_host_names_are_refused() -> None:
    assert_refused(
        "host names are not accepted",
        prod_settings,
        ollama_base_url="http://ollama.example.com:11434",
        ollama_allow_private_network=True,
    )


def test_ollama_url_must_be_http() -> None:
    assert_refused("absolute http\\(s\\) URL", prod_settings, ollama_base_url="ftp://127.0.0.1")


# --- Field validation ----------------------------------------------------------------


@pytest.mark.parametrize("ttl", [SESSION_TTL_MIN_SECONDS - 1, SESSION_TTL_MAX_SECONDS + 1])
def test_session_ttl_must_be_within_firebase_limits(ttl: int) -> None:
    assert_refused("session_ttl_seconds", prod_settings, session_ttl_seconds=ttl)


@pytest.mark.parametrize(
    "project_id", ["Findback-Prod", "short", "1findback", "findback_prod", "findback-", "a" * 31]
)
def test_project_id_format(project_id: str) -> None:
    assert_refused("project ID", prod_settings, firebase_project_id=project_id)


@pytest.mark.parametrize(
    "origin",
    ["https://findback.example.edu/app", "findback.example.edu", "https://u@findback.example.edu"],
)
def test_origin_format(origin: str) -> None:
    assert_refused("origin must be", prod_settings, frontend_origin=origin)


def test_unknown_settings_are_refused() -> None:
    assert_refused("extra", prod_settings, debug_backdoor=True)


def test_environment_is_required() -> None:
    values = dict(PROD_BASE)
    del values["env"]
    with pytest.raises(ValidationError, match="env"):
        build(**values)


# --- Loading from the process environment --------------------------------------------


def test_load_settings_reads_process_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, emulator_env: dict[str, str]
) -> None:
    monkeypatch.chdir(tmp_path)  # no .env file here
    monkeypatch.setenv("FINDBACK_ENV", "dev")
    monkeypatch.setenv("FINDBACK_FIREBASE_PROJECT_ID", "demo-findback-dev")
    settings = load_settings()
    assert settings.env is Environment.DEV
    assert settings.firestore_emulator_host == emulator_env["FIRESTORE_EMULATOR_HOST"]
    assert settings.firebase_auth_emulator_host == emulator_env["FIREBASE_AUTH_EMULATOR_HOST"]


def test_load_settings_refuses_missing_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValidationError):
        load_settings()


def test_emulator_values_from_env_file_alone_are_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "FINDBACK_ENV=dev\n"
        "FINDBACK_FIREBASE_PROJECT_ID=demo-findback-dev\n"
        "FIRESTORE_EMULATOR_HOST=127.0.0.1:8080\n"
        "FIREBASE_AUTH_EMULATOR_HOST=127.0.0.1:9099\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError, match="must be set in the process environment"):
        load_settings()


# --- .env.example stays loadable (Phase 10 parity, audit follow-up) ---------------------------

ENV_EXAMPLE = Path(__file__).resolve().parents[3] / ".env.example"
PREFIX = "FINDBACK_"


def example_lines() -> list[str]:
    return ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()


def test_every_active_findback_variable_in_the_example_is_a_backend_setting() -> None:
    """Settings refuse unknown FINDBACK_ variables in .env, so a copy must still load."""
    active = [line.split("=", 1)[0] for line in example_lines() if line.startswith(PREFIX)]
    assert active
    unknown = [name for name in active if name[len(PREFIX) :].lower() not in Settings.model_fields]
    assert unknown == []


def test_every_backend_setting_is_documented_in_the_example() -> None:
    """A setting missing from .env.example is a setting nobody knows how to turn."""
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    missing = [
        name
        for name, field in Settings.model_fields.items()
        if f"{PREFIX}{name.upper()}=" not in text
        and not any(f"{alias}=" in text for alias in getattr(field.validation_alias, "choices", []))
    ]
    assert missing == []


def test_the_frontend_address_is_documented_only_as_a_comment() -> None:
    from findback_frontend.config import API_URL_VAR, DEFAULT_API_URL

    lines = example_lines()
    assert f"# {API_URL_VAR}={DEFAULT_API_URL}" in lines
    assert not [line for line in lines if line.startswith(f"{API_URL_VAR}=")]
    assert API_URL_VAR[len(PREFIX) :].lower() not in Settings.model_fields
