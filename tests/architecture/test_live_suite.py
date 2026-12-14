"""The live suite (``tests_live``, Phase 6B-1) stays opt-in and inside its limits.

Offline: these tests check the gate and the allowlist themselves and never run a live
test. ``SocketGuard`` is tested through its wrappers, never installed here, so this
suite's own network guard stays in place.
"""

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import httpx
import pytest
from tests_live import _gate
from tests_live._allowlist import (
    AllowlistTransport,
    BlockedError,
    SocketGuard,
    allowlisted_session,
    check_request,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PROJECT = "findback-live-check"
SECRET = "do-not-print-this-value"  # noqa: S105 (test value)
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 (a public address)


class Setup:
    """A complete, valid configuration in a temporary folder; tests break one thing."""

    def __init__(self, folder: Path) -> None:
        self.repo = folder / "repo"
        self.repo.mkdir()
        self.key_file = folder / "key.json"
        self.env_file = folder / "live.env"
        self.key: dict[str, Any] = {
            "type": "service_account",
            "project_id": PROJECT,
            "private_key": SECRET,
            "token_uri": TOKEN_URL,
        }
        self.values = {
            _gate.PROJECT_ID: PROJECT,
            _gate.OAUTH_CLIENT_ID: "client.apps.googleusercontent.com",
            _gate.KEY_FILE: str(self.key_file),
        }
        self.environ = {
            _gate.OPT_IN: "1",
            _gate.CONFIRM_PROJECT: PROJECT,
            _gate.ENV_FILE: str(self.env_file),
        }
        self.proxies: dict[str, str] = {}

    def load(self) -> _gate.LiveConfig:
        self.key_file.write_text(json.dumps(self.key), encoding="utf-8")
        lines = [f"{name}={value}" for name, value in self.values.items()]
        self.env_file.write_text("\n".join(lines), encoding="utf-8")
        return _gate.load_live_config(self.environ, self.repo, proxies=self.proxies)

    def refusal(self) -> str:
        with pytest.raises(_gate.LiveSuiteRefusedError) as refused:
            self.load()
        message = str(refused.value)
        assert SECRET not in message
        assert PROJECT not in message
        return message


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


# --- the normal run never includes it -------------------------------------------------


def test_default_run_does_not_collect_the_live_suite() -> None:
    config = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert config["tool"]["pytest"]["ini_options"]["testpaths"] == ["tests"]


def run_pytest(*args: str) -> subprocess.CompletedProcess[str]:
    environ = {k: v for k, v in os.environ.items() if not k.startswith(("FINDBACK_", "PYTEST_"))}
    return subprocess.run(  # noqa: S603 (fixed arguments)
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "--collect-only", *args],
        cwd=REPO_ROOT,
        env=environ,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_live_suite_refuses_to_start_without_opting_in() -> None:
    result = run_pytest("tests_live")
    assert result.returncode == pytest.ExitCode.USAGE_ERROR
    assert "set FINDBACK_LIVE_6B=1 to opt in" in result.stderr
    assert "test_live_google" not in result.stdout


def test_live_suite_is_empty_under_the_normal_configuration() -> None:
    result = run_pytest("-c", "pyproject.toml", "tests_live")
    assert result.returncode == pytest.ExitCode.NO_TESTS_COLLECTED
    assert "test_live_google" not in result.stdout


# --- the gate -------------------------------------------------------------------------


def test_complete_configuration_is_accepted(setup: Setup) -> None:
    config = setup.load()
    assert (config.project_id, config.key_file) == (PROJECT, setup.key_file)
    assert config.web_api_key is None
    assert config.oauth_client_secret is None


def test_optional_secrets_are_loaded_but_never_shown(setup: Setup) -> None:
    setup.values |= {_gate.WEB_API_KEY: SECRET, _gate.OAUTH_CLIENT_SECRET: SECRET}
    config = setup.load()
    assert config.web_api_key is not None
    assert config.web_api_key.get_secret_value() == SECRET
    assert config.oauth_client_secret is not None
    assert SECRET not in repr(config)


@pytest.mark.parametrize("value", [None, "", "0", "true"])
def test_opt_in_must_be_explicit(setup: Setup, value: str | None) -> None:
    setup.environ.pop(_gate.OPT_IN)
    if value is not None:
        setup.environ[_gate.OPT_IN] = value
    assert _gate.OPT_IN in setup.refusal()


@pytest.mark.parametrize("name", _gate.REQUIRED)
def test_missing_variable_is_refused(setup: Setup, name: str) -> None:
    setup.values[name] = ""
    assert f"{name} is missing or empty" in setup.refusal()


@pytest.mark.parametrize("confirmation", [None, "findback-something-else"])
def test_project_must_be_confirmed(setup: Setup, confirmation: str | None) -> None:
    setup.environ.pop(_gate.CONFIRM_PROJECT)
    if confirmation is not None:
        setup.environ[_gate.CONFIRM_PROJECT] = confirmation
    assert _gate.CONFIRM_PROJECT in setup.refusal()


def test_emulator_project_is_refused(setup: Setup) -> None:
    setup.values[_gate.PROJECT_ID] = setup.key["project_id"] = "demo-findback-test"
    setup.environ[_gate.CONFIRM_PROJECT] = "demo-findback-test"
    assert "emulator project" in setup.refusal()


@pytest.mark.parametrize(
    "name", ["FIREBASE_AUTH_EMULATOR_HOST", "FIRESTORE_EMULATOR_HOST", _gate.SDK_LOGGING_VAR]
)
def test_unsafe_environment_is_refused(setup: Setup, name: str) -> None:
    setup.environ[name] = "127.0.0.1:9099"
    assert f"{name} must not be set" in setup.refusal()


def test_proxy_is_refused(setup: Setup) -> None:
    setup.proxies = {"https": "http://proxy.example"}
    assert "proxy" in setup.refusal()
    setup.proxies = {}
    setup.environ["HTTPS_PROXY"] = "http://proxy.example"
    assert "proxy" in setup.refusal()


def test_missing_files_are_refused(setup: Setup) -> None:
    setup.values[_gate.KEY_FILE] = str(setup.key_file.with_name("absent.json"))
    assert f"{_gate.KEY_FILE} does not name a file" in setup.refusal()
    setup.environ[_gate.ENV_FILE] = str(setup.env_file.with_name("absent.env"))
    assert f"{_gate.ENV_FILE} does not name a file" in setup.refusal()


def test_credentials_inside_the_repository_are_refused(setup: Setup) -> None:
    setup.key_file = setup.repo / "key.json"
    setup.values[_gate.KEY_FILE] = str(setup.key_file)
    assert "key is inside the repository" in setup.refusal()
    setup.env_file = setup.repo / "live.env"
    setup.environ[_gate.ENV_FILE] = str(setup.env_file)
    assert "environment file is inside the repository" in setup.refusal()


@pytest.mark.parametrize(
    ("field", "value", "problem"),
    [
        ("type", "authorized_user", "not a service-account key"),
        ("project_id", "another-project", "another project"),
        ("token_uri", "https://token.example/", "another token endpoint"),
        ("universe_domain", "example.com", "another universe_domain"),
    ],
)
def test_unexpected_key_file_is_refused(setup: Setup, field: str, value: str, problem: str) -> None:
    setup.key[field] = value
    assert problem in setup.refusal()


# --- the allowlist --------------------------------------------------------------------

BLOCKED = [
    ("POST", "https://firestore.googleapis.com/v1/projects/p/databases/(default)/documents"),
    ("POST", "https://identitytoolkit.googleapis.com/v1/accounts:signUp"),
    ("POST", "https://identitytoolkit.googleapis.com/v1/projects/p/accounts:delete"),
    ("GET", TOKEN_URL),
    ("POST", "http://oauth2.googleapis.com/token"),
    ("POST", "https://oauth2.googleapis.com:8443/token"),
    ("POST", "https://oauth2.googleapis.com/token?key=value"),
    ("POST", "https://oauth2.googleapis.com.evil.example/token"),
    ("POST", "https://oauth2.googleapis.com@evil.example/token"),
]


@pytest.mark.parametrize(("method", "url"), BLOCKED)
def test_requests_outside_the_allowlist_are_blocked(method: str, url: str) -> None:
    def never(_request: httpx.Request) -> httpx.Response:
        pytest.fail("the request left the allowlist")

    with pytest.raises(BlockedError):
        check_request(method, url)
    with (
        httpx.Client(transport=AllowlistTransport(httpx.MockTransport(never))) as client,
        pytest.raises(BlockedError),
    ):
        client.request(method, url)
    with allowlisted_session() as session, pytest.raises(BlockedError):
        session.request(method, url, timeout=1)


def test_allowed_answer_can_be_replayed_without_the_network() -> None:
    calls: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(200, json={"key": "certificate"})

    transport = AllowlistTransport(httpx.MockTransport(answer))
    certs = "https://www.googleapis.com/oauth2/v1/certs"
    with httpx.Client(transport=transport) as client:
        assert client.get(certs).json() == {"key": "certificate"}
    with httpx.Client(transport=transport.replay()) as client:
        assert client.get(certs).json() == {"key": "certificate"}
    assert calls == ["www.googleapis.com"]


def test_closing_the_client_closes_the_real_transport() -> None:
    class Inner(httpx.MockTransport):
        closed = False

        def close(self) -> None:
            self.closed = True

    inner = Inner(lambda _request: httpx.Response(200))
    with httpx.Client(transport=AllowlistTransport(inner)):
        assert not inner.closed
    assert inner.closed


def test_sockets_reach_only_the_addresses_of_allowed_hosts() -> None:
    connected: list[tuple[str, int]] = []
    guard = SocketGuard()
    resolve = guard.resolving(lambda *_args: [(0, 0, 0, "", ("192.0.2.1", 443))])
    connect = guard.connecting(lambda _sock, address: connected.append(address))
    with pytest.raises(BlockedError):
        connect(None, ("192.0.2.1", 443))  # nothing resolved yet
    with pytest.raises(BlockedError):
        resolve("firestore.googleapis.com", 443)
    resolve("www.googleapis.com", 443)
    connect(None, ("192.0.2.1", 443))
    with pytest.raises(BlockedError):
        connect(None, ("192.0.2.2", 443))
    assert connected == [("192.0.2.1", 443)]
