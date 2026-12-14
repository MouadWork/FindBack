"""Fake Google identities for the dev login (auth/dev_identity.py): emulator only."""

import base64
import json
from typing import Any

import pytest

from findback_backend.auth.dev_identity import (
    DEV_GOOGLE_CLIENT_ID,
    FAKE_TOKEN_TTL_SECONDS,
    GOOGLE_ISSUER,
    MAX_DISPLAY_NAME_LENGTH,
    MAX_EMAIL_LENGTH,
    DevIdentity,
    DevIdentityRefusedError,
    InvalidDevIdentityError,
    dev_subject,
    ensure_dev_identity_allowed,
    fake_google_id_token,
    parse_dev_identity,
)
from findback_backend.settings import AUTH_EMULATOR_VAR, Environment, Settings
from tests._factories import settings_for
from tests.fakes.clock import FakeClock

START_MS = 1_800_000_000_123
IDENTITY = DevIdentity(email="amine@example.edu", display_name="Amine")


def decode(part: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    return data


# --- the form -------------------------------------------------------------------------


def test_identity_is_normalised() -> None:
    assert parse_dev_identity("  Amine@Example.EDU ", "  Amine  ") == IDENTITY


@pytest.mark.parametrize(
    "email",
    [
        "",
        "amine",
        "amine@",
        "@example.edu",
        "amine@example",
        "amine@@example.edu",
        "ami ne@example.edu",
        "amine@exa_mple.edu",
        "<script>@example.edu",
        "a" * (MAX_EMAIL_LENGTH - len("@example.edu") + 1) + "@example.edu",
    ],
)
def test_bad_emails_are_refused(email: str) -> None:
    with pytest.raises(InvalidDevIdentityError) as info:
        parse_dev_identity(email, "Amine")
    # A fixed message: the input is never echoed.
    assert str(info.value) == "Enter an email address such as amine@example.edu."


def test_longest_email_is_accepted() -> None:
    email = "a" * (MAX_EMAIL_LENGTH - len("@example.edu")) + "@example.edu"
    assert parse_dev_identity(email, "Amine").email == email


@pytest.mark.parametrize(
    "name", ["", "   ", "x" * (MAX_DISPLAY_NAME_LENGTH + 1), "Am\x00ine", "Am\nine", "A\x7f"]
)
def test_bad_display_names_are_refused(name: str) -> None:
    with pytest.raises(InvalidDevIdentityError, match="display name"):
        parse_dev_identity("amine@example.edu", name)


@pytest.mark.parametrize("name", ["A", "x" * MAX_DISPLAY_NAME_LENGTH, "Amine \u00e9\u4e2d"])
def test_display_name_limits_are_accepted(name: str) -> None:
    assert parse_dev_identity("amine@example.edu", name).display_name == name


def test_errors_are_value_errors_with_fixed_messages() -> None:
    assert issubclass(InvalidDevIdentityError, ValueError)
    with pytest.raises(InvalidDevIdentityError, match=r"^Enter an email address"):
        parse_dev_identity("nope", "Amine")


# --- the fake token -------------------------------------------------------------------


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize("env", [Environment.DEV, Environment.TEST])
def test_fake_token_is_an_unsigned_google_token(env: Environment) -> None:
    token = fake_google_id_token(settings_for(env), IDENTITY, FakeClock(START_MS))
    header, payload, signature = token.split(".")
    assert signature == ""
    assert decode(header) == {"alg": "none", "typ": "JWT"}
    now = START_MS // 1000
    assert decode(payload) == {
        "iss": GOOGLE_ISSUER,
        "aud": DEV_GOOGLE_CLIENT_ID,
        "sub": dev_subject("amine@example.edu"),
        "email": "amine@example.edu",
        "email_verified": True,
        "name": "Amine",
        "iat": now,
        "exp": now + FAKE_TOKEN_TTL_SECONDS,
    }


def test_subject_is_stable_and_distinct_per_email() -> None:
    first = dev_subject("amine@example.edu")
    assert first == dev_subject("amine@example.edu")
    assert first != dev_subject("mouad@example.edu")
    assert first.startswith("dev-")
    assert len(first) == len("dev-") + 32
    assert "amine" not in first


def test_production_never_gets_a_fake_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(AUTH_EMULATOR_VAR, raising=False)
    prod = settings_for(Environment.PROD)
    with pytest.raises(DevIdentityRefusedError):
        ensure_dev_identity_allowed(prod)
    with pytest.raises(DevIdentityRefusedError):
        fake_google_id_token(prod, IDENTITY, FakeClock(START_MS))


def unchecked(base: Environment, **changes: Any) -> Settings:
    """Settings that skip validation, to prove the second line of defence on its own."""
    return settings_for(base).model_copy(update=changes)


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize(
    "settings",
    [
        pytest.param(lambda: unchecked(Environment.TEST, env=Environment.PROD), id="prod env"),
        pytest.param(
            lambda: unchecked(Environment.DEV, firebase_project_id="findback-campus-prod"),
            id="real project",
        ),
        pytest.param(
            lambda: unchecked(Environment.TEST, firebase_auth_emulator_host=None), id="no host"
        ),
        pytest.param(
            lambda: unchecked(Environment.TEST, firebase_auth_emulator_host="10.0.0.5:9099"),
            id="private host",
        ),
        pytest.param(
            lambda: unchecked(Environment.TEST, firebase_auth_emulator_host="emulator:9099"),
            id="host name",
        ),
        pytest.param(
            lambda: unchecked(Environment.TEST, firebase_auth_emulator_host="127.0.0.1:9100"),
            id="differs from the process",
        ),
    ],
)
def test_every_condition_is_required(settings: Any) -> None:
    with pytest.raises(DevIdentityRefusedError):
        fake_google_id_token(settings(), IDENTITY, FakeClock(START_MS))


@pytest.mark.usefixtures("emulator_env")
def test_emulator_variable_removed_from_the_process_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = settings_for(Environment.TEST)
    monkeypatch.delenv(AUTH_EMULATOR_VAR)
    with pytest.raises(DevIdentityRefusedError):
        ensure_dev_identity_allowed(settings)


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize("host", ["localhost:9099", "[::1]:9099", "127.0.0.2:9099"])
def test_loopback_hosts_are_accepted(host: str, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = unchecked(Environment.TEST, firebase_auth_emulator_host=host)
    monkeypatch.setenv(AUTH_EMULATOR_VAR, host)
    ensure_dev_identity_allowed(settings)
