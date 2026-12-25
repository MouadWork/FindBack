"""The Web API key helper of ``scripts/run_backend.ps1 -FirebaseKeyFile``. No network."""

from collections.abc import Callable
from types import SimpleNamespace, TracebackType
from typing import Any

import google.auth
import pytest
from google.auth.exceptions import DefaultCredentialsError
from requests import ConnectionError as NoConnection

from findback_backend.tools import firebase_web_key

CONFIG = {"client": {"apiKey": "web-api-key-value"}, "signIn": {"email": {"enabled": True}}}
asked: list[tuple[str, str]] = []


def google_answers(monkeypatch: pytest.MonkeyPatch, answer: Callable[[], Any]) -> None:
    class Session:
        def __init__(self, credentials: object) -> None:
            assert credentials == "the service account"

        def __enter__(self) -> "Session":
            return self

        def __exit__(
            self,
            kind: type[BaseException] | None,
            error: BaseException | None,
            trace: TracebackType | None,
        ) -> None:
            return None

        def request(self, method: str, url: str, *, timeout: float) -> Any:
            assert 0 < timeout <= 30
            asked.append((method, url))
            return answer()

    def service_account(*, scopes: tuple[str, ...]) -> tuple[str, str]:
        assert scopes
        return "the service account", "my-proj"

    asked.clear()
    monkeypatch.setattr(google.auth, "default", service_account)
    monkeypatch.setattr(firebase_web_key, "AuthorizedSession", Session)


def reply(status: int, body: object) -> Callable[[], Any]:
    return lambda: SimpleNamespace(status_code=status, json=lambda: body)


def test_it_prints_only_the_key_after_one_read(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    google_answers(monkeypatch, reply(200, CONFIG))
    assert firebase_web_key.main() == 0
    assert capsys.readouterr() == ("web-api-key-value\n", "")
    url = "https://identitytoolkit.googleapis.com/admin/v2/projects/my-proj/config"
    assert asked == [("GET", url)]


def test_it_says_when_email_sign_in_is_off(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    google_answers(monkeypatch, reply(200, {"client": CONFIG["client"]}))
    assert firebase_web_key.main() == 0
    out, err = capsys.readouterr()
    assert out == "web-api-key-value\n"
    assert "Email/Password sign-in is off" in err


@pytest.mark.parametrize("body", [{}, {"client": {}}, {"client": {"apiKey": ""}}, ["unexpected"]])
def test_a_project_without_a_key_is_an_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], body: object
) -> None:
    google_answers(monkeypatch, reply(200, body))
    assert firebase_web_key.main() == 1
    out, err = capsys.readouterr()
    assert (out, "did not name a Web API key" in err) == ("", True)


def test_a_refusal_shows_the_status_and_not_googles_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    google_answers(monkeypatch, reply(403, {"error": {"message": "account x@y is not allowed"}}))
    assert firebase_web_key.main() == 1
    out, err = capsys.readouterr()
    assert (out, "HTTP 403" in err, "x@y" in err) == ("", True, False)


@pytest.mark.parametrize(
    "error",
    [NoConnection("host"), DefaultCredentialsError("path")],  # type: ignore[no-untyped-call]
)
def test_no_connection_or_a_bad_file_is_explained(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], error: Exception
) -> None:
    def fail() -> Any:
        raise error

    google_answers(monkeypatch, fail)
    assert firebase_web_key.main() == 1
    assert "internet connection" in capsys.readouterr().err
