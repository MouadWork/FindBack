"""The session cookie's name per environment, the same on both sides (Phase 11 fix).

The backend sets ``__Host-findback_session`` in production and ``findback_session`` elsewhere;
the frontend must read exactly that one name and never the other.
"""

from types import SimpleNamespace

import httpx
import pytest

import findback_frontend.session as session
from findback_backend.settings import EMULATOR_PROFILES, Environment
from findback_contracts.auth import PROD_SESSION_COOKIE, SESSION_COOKIE
from findback_frontend.config import (
    API_URL_VAR,
    ENV_VAR,
    ConfigError,
    FrontendConfig,
    load_config,
)
from tests._factories import settings_for

PROD_API = "https://findback.example.edu"


def test_development_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_VAR, raising=False)
    config = load_config()
    assert not config.production
    assert config.session_cookie == SESSION_COOKIE == "findback_session"


@pytest.mark.parametrize("env", ["dev", "test", " DEV "])
def test_dev_and_test_read_the_plain_cookie(monkeypatch: pytest.MonkeyPatch, env: str) -> None:
    monkeypatch.setenv(ENV_VAR, env)
    assert load_config().session_cookie == "findback_session"


def test_production_reads_the_host_prefixed_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_VAR, "prod")
    monkeypatch.setenv(API_URL_VAR, PROD_API)
    config = load_config()
    assert config.production
    assert config.session_cookie == PROD_SESSION_COOKIE == "__Host-findback_session"


def test_production_refuses_a_plain_http_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Secure cookie is never sent over http, so this setup could never sign anyone in."""
    monkeypatch.setenv(ENV_VAR, "prod")
    monkeypatch.setenv(API_URL_VAR, "http://findback.example.edu")
    with pytest.raises(ConfigError, match="https"):
        load_config()


def test_preview_reads_the_plain_cookie_and_has_no_development_links(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(ENV_VAR, "preview")
    monkeypatch.delenv(API_URL_VAR, raising=False)
    config = load_config()
    assert config.session_cookie == "findback_session"
    assert not config.dev_tools
    assert not config.production


def test_preview_refuses_a_backend_on_another_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    """A real session in a cookie that is not Secure must never cross a network."""
    monkeypatch.setenv(ENV_VAR, "preview")
    monkeypatch.setenv(API_URL_VAR, PROD_API)
    with pytest.raises(ConfigError, match="loopback"):
        load_config()


@pytest.mark.parametrize("env", ["production", "staging", ""])
def test_an_unknown_environment_is_refused(monkeypatch: pytest.MonkeyPatch, env: str) -> None:
    monkeypatch.setenv(ENV_VAR, env)
    with pytest.raises(ConfigError, match=ENV_VAR):
        load_config()


@pytest.mark.parametrize("env", list(Environment), ids=lambda env: env.value)
def test_frontend_and_backend_agree(env: Environment, request: pytest.FixtureRequest) -> None:
    if env in EMULATOR_PROFILES:
        request.getfixturevalue("emulator_env")
    backend = settings_for(env).session_cookie_name
    frontend = FrontendConfig(PROD_API, production=env is Environment.PROD).session_cookie
    assert frontend == backend


def _browser_sends(monkeypatch: pytest.MonkeyPatch, cookies: dict[str, str]) -> None:
    monkeypatch.setattr(session, "st", SimpleNamespace(context=SimpleNamespace(cookies=cookies)))


BOTH = {SESSION_COOKIE: "plain-session", PROD_SESSION_COOKIE: "host-session"}


def test_development_reads_only_the_plain_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_VAR, raising=False)
    _browser_sends(monkeypatch, BOTH)
    assert session.session_token() == "plain-session"


def test_production_reads_only_the_host_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_VAR, "prod")
    monkeypatch.setenv(API_URL_VAR, PROD_API)
    _browser_sends(monkeypatch, BOTH)
    assert session.session_token() == "host-session"


def test_production_ignores_a_plain_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    """A cookie without the prefix may come from another host: it is never a session."""
    monkeypatch.setenv(ENV_VAR, "prod")
    monkeypatch.setenv(API_URL_VAR, PROD_API)
    _browser_sends(monkeypatch, {SESSION_COOKIE: "planted-session"})
    assert session.session_token() is None


def test_an_empty_cookie_is_no_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_VAR, raising=False)
    _browser_sends(monkeypatch, {SESSION_COOKIE: ""})
    assert session.session_token() is None


# --- the server-side connection to the backend --------------------------------------------


def test_localhost_is_reached_over_ipv4_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression (Chrome run, 2026-12-17): each client to ``localhost`` waited ~2.3 s.

    uvicorn listens on 127.0.0.1; ``localhost`` resolved to ``::1`` first.
    """
    made: list[dict[str, object]] = []
    real = httpx.HTTPTransport

    def transport(**options: object) -> httpx.HTTPTransport:
        made.append(options)
        return real()

    monkeypatch.setattr(httpx, "HTTPTransport", transport)
    assert isinstance(session.server_transport("http://localhost:8000"), real)
    assert made == [{"local_address": "127.0.0.1"}]


@pytest.mark.parametrize(
    "url",
    ["https://findback.example.edu", "http://127.0.0.1:8000", "https://localhost.example.edu"],
)
def test_other_backends_keep_the_default_transport(url: str) -> None:
    assert session.server_transport(url) is None


def test_the_default_client_uses_the_loopback_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[object] = []

    class Recorder:
        def __init__(self, api_url: str, token: str | None, *, transport: object) -> None:
            seen.append((api_url, token, transport))

    monkeypatch.setattr(session, "FindBackApi", Recorder)
    monkeypatch.setattr(session, "server_transport", lambda url: f"transport for {url}")
    config = FrontendConfig(api_url="http://localhost:8000")
    session._default_factory(config, "token-1")
    assert seen == [("http://localhost:8000", "token-1", "transport for http://localhost:8000")]
