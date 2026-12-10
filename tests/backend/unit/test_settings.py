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
def test_prod_requires_oauth_client(missing: str) -> None:
    assert_refused("requires Google OAuth client", prod_settings, **{missing: None})


def test_all_problems_are_reported_together(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    with pytest.raises(ValidationError) as caught:
        prod_settings(firebase_project_id="demo-findback", frontend_origin=None)
    message = str(caught.value)
    for fragment in ("demo-", "emulator configuration", "FINDBACK_FRONTEND_ORIGIN"):
        assert fragment in message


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
