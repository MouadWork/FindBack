"""Cookie attributes per environment (auth/cookies.py, Phase 6 step 4)."""

from types import SimpleNamespace
from typing import cast

import pytest
from starlette.responses import Response

from findback_backend.api.registry import API_PREFIX
from findback_backend.auth.cookies import (
    EXPIRED,
    MAX_COOKIE_VALUE_CHARS,
    OAUTH_COOKIE_MAX_AGE_SECONDS,
    OAUTH_COOKIE_NAME,
    OAUTH_COOKIE_PATH,
    CookieSpec,
    clear_oauth_cookie,
    clear_session_cookie,
    oauth_cookie_spec,
    session_cookie_spec,
    set_oauth_cookie,
    set_session_cookie,
)
from findback_backend.security.tokens import TokenPurpose, TokenSigner
from findback_backend.settings import (
    SESSION_TTL_DEFAULT_SECONDS,
    SESSION_TTL_MIN_SECONDS,
    Environment,
    Settings,
)
from tests._factories import settings_for

ALL_ENVS = list(Environment)
SESSION_VALUE = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ1MSJ9.c2lnbmF0dXJl-_"


@pytest.fixture(autouse=True)
def _emulator_vars_for_emulator_profiles(request: pytest.FixtureRequest) -> None:
    """Dev/test settings require the emulator variables; prod settings refuse them."""
    callspec = getattr(request.node, "callspec", None)
    env = callspec.params.get("env") if callspec is not None else None
    if env in {Environment.DEV, Environment.TEST}:
        request.getfixturevalue("emulator_env")


def set_cookie_headers(response: Response) -> list[str]:
    return [v.decode("latin-1") for k, v in response.raw_headers if k == b"set-cookie"]


def parse(header: str) -> tuple[str, str, dict[str, str]]:
    """Split one Set-Cookie header into name, value and lower-cased attributes."""
    first, *rest = (part.strip() for part in header.split(";"))
    name, _, value = first.partition("=")
    attributes: dict[str, str] = {}
    for item in rest:
        key, _, val = item.partition("=")
        attributes[key.lower()] = val
    return name, value, attributes


def only_cookie(response: Response) -> tuple[str, str, dict[str, str]]:
    headers = set_cookie_headers(response)
    assert len(headers) == 1
    return parse(headers[0])


# --- session cookie -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("env", "name", "secure"),
    [
        (Environment.DEV, "findback_session", False),
        (Environment.TEST, "findback_session", False),
        (Environment.PROD, "__Host-findback_session", True),
    ],
)
def test_session_cookie_spec_per_environment(env: Environment, name: str, secure: bool) -> None:
    assert session_cookie_spec(settings_for(env)) == CookieSpec(
        name=name, path="/", max_age=SESSION_TTL_DEFAULT_SECONDS, secure=secure
    )


def test_session_cookie_in_production() -> None:
    response = Response()
    set_session_cookie(response, settings_for(Environment.PROD), SESSION_VALUE)
    name, value, attributes = only_cookie(response)
    assert (name, value) == ("__Host-findback_session", SESSION_VALUE)
    assert attributes == {
        "httponly": "",
        "max-age": str(SESSION_TTL_DEFAULT_SECONDS),
        "path": "/",
        "samesite": "lax",
        "secure": "",
    }


@pytest.mark.parametrize("env", [Environment.DEV, Environment.TEST])
def test_session_cookie_in_dev_and_test(env: Environment) -> None:
    response = Response()
    set_session_cookie(response, settings_for(env), SESSION_VALUE)
    name, value, attributes = only_cookie(response)
    assert (name, value) == ("findback_session", SESSION_VALUE)
    assert attributes == {
        "httponly": "",
        "max-age": str(SESSION_TTL_DEFAULT_SECONDS),
        "path": "/",
        "samesite": "lax",
    }


@pytest.mark.parametrize("env", ALL_ENVS)
def test_no_cookie_ever_has_a_domain_or_expires_when_set(env: Environment) -> None:
    response = Response()
    set_session_cookie(response, settings_for(env), SESSION_VALUE)
    set_oauth_cookie(response, settings_for(env), "v1.k1.AAAA.BBBB")
    for header in set_cookie_headers(response):
        _, _, attributes = parse(header)
        assert "domain" not in attributes
        assert "expires" not in attributes


def test_host_prefix_rules_hold_in_production() -> None:
    # __Host- cookies must be Secure, have Path=/ and no Domain, or browsers drop them.
    spec = session_cookie_spec(settings_for(Environment.PROD))
    assert spec.name.startswith("__Host-")
    assert spec.secure
    assert spec.path == "/"


def test_host_prefix_without_secure_is_refused() -> None:
    inconsistent = cast(
        Settings,
        SimpleNamespace(
            session_cookie_name="__Host-findback_session",
            session_ttl_seconds=SESSION_TTL_DEFAULT_SECONDS,
            cookie_secure=False,
        ),
    )
    with pytest.raises(RuntimeError, match="Secure"):
        session_cookie_spec(inconsistent)


def test_session_max_age_follows_the_configured_ttl(emulator_env: dict[str, str]) -> None:
    del emulator_env  # dev settings need the emulator variables
    settings = settings_for(Environment.DEV).model_copy(
        update={"session_ttl_seconds": SESSION_TTL_MIN_SECONDS}
    )
    response = Response()
    set_session_cookie(response, settings, SESSION_VALUE)
    assert only_cookie(response)[2]["max-age"] == str(SESSION_TTL_MIN_SECONDS)


@pytest.mark.parametrize("env", ALL_ENVS)
def test_clearing_the_session_cookie_repeats_its_attributes(env: Environment) -> None:
    settings = settings_for(env)
    spec = session_cookie_spec(settings)
    response = Response()
    clear_session_cookie(response, settings)
    name, value, attributes = only_cookie(response)
    assert (name, value) == (spec.name, '""')
    expected = {
        "expires": EXPIRED,
        "httponly": "",
        "max-age": "0",
        "path": "/",
        "samesite": "lax",
    }
    if spec.secure:
        expected["secure"] = ""
    assert attributes == expected


# --- OAuth cookie ---------------------------------------------------------------------


def test_oauth_cookie_path_is_the_auth_router_path() -> None:
    assert OAUTH_COOKIE_PATH == API_PREFIX + "/auth"


@pytest.mark.parametrize("env", ALL_ENVS)
def test_oauth_cookie_attributes(env: Environment) -> None:
    settings = settings_for(env)
    response = Response()
    set_oauth_cookie(response, settings, "v1.k1.AAAA.BBBB")
    name, value, attributes = only_cookie(response)
    assert (name, value) == (OAUTH_COOKIE_NAME, "v1.k1.AAAA.BBBB")
    expected = {
        "httponly": "",
        "max-age": str(OAUTH_COOKIE_MAX_AGE_SECONDS),
        "path": "/api/v1/auth",
        "samesite": "lax",
    }
    if env is Environment.PROD:
        expected["secure"] = ""
    assert attributes == expected
    assert oauth_cookie_spec(settings).max_age == 600


@pytest.mark.parametrize("env", ALL_ENVS)
def test_clearing_the_oauth_cookie_repeats_its_path(env: Environment) -> None:
    response = Response()
    clear_oauth_cookie(response, settings_for(env))
    name, value, attributes = only_cookie(response)
    assert (name, value) == (OAUTH_COOKIE_NAME, '""')
    assert attributes["path"] == "/api/v1/auth"
    assert attributes["max-age"] == "0"
    assert attributes["expires"] == EXPIRED
    assert ("secure" in attributes) is (env is Environment.PROD)
    assert "httponly" in attributes


def test_a_signed_oauth_state_token_fits_the_cookie() -> None:
    signer = TokenSigner({"k1": b"k" * 32}, "k1")
    token = signer.sign(
        TokenPurpose.OAUTH_STATE,
        OAUTH_COOKIE_MAX_AGE_SECONDS,
        {"state": "s" * 43, "nonce": "n" * 43, "pkce": "p" * 64},
    )
    response = Response()
    set_oauth_cookie(response, settings_for(Environment.PROD), token)
    _, value, _ = only_cookie(response)
    assert signer.verify(value, TokenPurpose.OAUTH_STATE).data["pkce"] == "p" * 64


# --- values ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "",
        "a;b",
        "a b",
        'a"b',
        "a,b",
        "a=b",
        "a\\b",
        "a\r\nSet-Cookie: x=y",
        "caf\u00e9",
        "x" * (MAX_COOKIE_VALUE_CHARS + 1),
    ],
)
def test_unsafe_cookie_values_are_refused(value: str) -> None:
    response = Response()
    with pytest.raises(ValueError, match="cookie value") as info:
        set_session_cookie(response, settings_for(Environment.PROD), value)
    assert set_cookie_headers(response) == []
    if value:
        assert value not in str(info.value)


def test_longest_allowed_value_is_accepted() -> None:
    response = Response()
    set_session_cookie(response, settings_for(Environment.PROD), "x" * MAX_COOKIE_VALUE_CHARS)
    assert len(only_cookie(response)[1]) == MAX_COOKIE_VALUE_CHARS


def test_session_and_oauth_cookies_can_be_written_on_one_response() -> None:
    # The callback sets the session and clears the OAuth cookie in one redirect.
    settings = settings_for(Environment.PROD)
    response = Response()
    set_session_cookie(response, settings, SESSION_VALUE)
    clear_oauth_cookie(response, settings)
    names = [parse(h)[0] for h in set_cookie_headers(response)]
    assert names == ["__Host-findback_session", OAUTH_COOKIE_NAME]
