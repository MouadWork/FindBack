"""Diagnostics (decision D9): the API client, the status wording and the page."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_contracts.enums import DetectorStatus, FirestoreStatus, ProviderStatus
from findback_contracts.ops import DiagnosticsResponse
from findback_frontend.api_client import UNREACHABLE, ApiError
from findback_frontend.presentation import diagnostic_lines
from findback_frontend.views.diagnostics import FAILED, NOT_AVAILABLE
from tests.frontend.fake_backend import FakeBackend, error

TIMEOUT = 30
APP = Path(__file__).resolve().parents[2] / "src" / "findback_frontend" / "streamlit_app.py"
INTERNAL = "Traceback at 127.0.0.1:8080 for demo-findback-dev"


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    fake = FakeBackend()
    monkeypatch.setattr(session, "client_factory", fake.factory)
    return fake


@pytest.fixture
def signed_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session, "session_token", lambda: "session-1")


def page() -> AppTest:
    def script() -> None:
        from findback_frontend.views import diagnostics

        diagnostics.render()

    return AppTest.from_function(script, default_timeout=TIMEOUT).run()


def ok(at: AppTest) -> AppTest:
    assert not at.exception, [e.value for e in at.exception]
    return at


def words(at: AppTest) -> str:
    parts: list[object] = [e.proto.body for e in at.get("html")]
    for kind in ("success", "error", "warning", "info"):
        parts += [e.value for e in getattr(at, kind)]
    return "\n".join(str(p) for p in parts)


def report(**fields: str) -> DiagnosticsResponse:
    base = {
        "firestore": "reachable",
        "localAi": "off",
        "cloudAi": "off",
        "detection": "unavailable",
    }
    return DiagnosticsResponse.model_validate(base | fields)


# --- API client ----------------------------------------------------------------------


def test_the_client_reads_the_report_with_the_session(backend: FakeBackend) -> None:
    with backend.client("session-1") as api:
        result = api.diagnostics()
    assert result is not None
    assert result.firestore is FirestoreStatus.REACHABLE
    assert result.local_ai is ProviderStatus.OFF
    assert result.detection is DetectorStatus.UNAVAILABLE
    request = backend.last("GET", "/diagnostics")
    assert request.headers["authorization"] == "Bearer session-1"


def test_a_missing_route_means_not_available(backend: FakeBackend) -> None:
    backend.diagnostics = None  # a production server has no such route
    with backend.client("session-1") as api:
        assert api.diagnostics() is None


def test_other_failures_are_errors(backend: FakeBackend) -> None:
    backend.fail["GET /diagnostics"] = error(503, "temporarily_unavailable")
    with backend.client("session-1") as api, pytest.raises(ApiError) as raised:
        api.diagnostics()
    assert raised.value.code == "temporarily_unavailable"


# --- Wording -------------------------------------------------------------------------


def test_everything_fine_has_no_problem() -> None:
    lines = diagnostic_lines(report())
    assert [line.title for line in lines] == [
        "Backend",
        "Firestore",
        "Local AI",
        "Cloud AI (Gemini)",
        "Object detection",
    ]
    assert not any(line.problem for line in lines)
    assert [line.status for line in lines] == ["OK", "Reachable", "Off", "Off", "Unavailable"]


def test_an_unreachable_database_and_a_broken_provider_are_problems() -> None:
    lines = diagnostic_lines(report(firestore="unreachable", cloudAi="unavailable"))
    problems = {line.title for line in lines if line.problem}
    assert problems == {"Firestore", "Cloud AI (Gemini)"}


def test_available_providers_and_detection_say_they_are_not_run() -> None:
    """The local AI's server is asked which models it has; no model is ever run."""
    lines = diagnostic_lines(report(localAi="available", detection="available"))
    by_title = {line.title: line for line in lines}
    assert by_title["Local AI"].text == "Set up and ready. This check never runs a model."
    assert "never runs" in by_title["Object detection"].text
    assert by_title["Local AI"].status == "Available"


# --- Page ----------------------------------------------------------------------------


@pytest.mark.usefixtures("backend")
def test_guests_see_the_sign_in_requirement() -> None:
    text = words(ok(page()))
    assert "Sign in to see diagnostics" in text
    assert "Reachable" not in text


@pytest.mark.usefixtures("signed_in")
def test_signed_in_users_see_every_status(backend: FakeBackend) -> None:
    at = ok(page())
    text = words(at)
    for label in ("Backend", "Firestore", "Local AI", "Cloud AI (Gemini)", "Object detection"):
        assert label in text
    assert "● Reachable" in text
    assert [e.value for e in at.success] == ["Everything that is switched on is working."]
    assert backend.last("GET", "/diagnostics")


@pytest.mark.usefixtures("signed_in")
def test_problems_are_flagged(backend: FakeBackend) -> None:
    assert backend.diagnostics is not None
    backend.diagnostics |= {"firestore": "unreachable", "localAi": "unavailable"}
    at = ok(page())
    assert at.warning
    assert not at.success
    text = words(at)
    assert "⚠ Unreachable" in text
    assert "⚠ Unavailable" in text


@pytest.mark.usefixtures("signed_in")
def test_a_server_without_diagnostics_says_so(backend: FakeBackend) -> None:
    backend.diagnostics = None
    at = ok(page())
    assert [e.value for e in at.info] == [NOT_AVAILABLE]
    assert not at.error


@pytest.mark.usefixtures("signed_in")
def test_backend_errors_show_no_internal_details(backend: FakeBackend) -> None:
    backend.fail["GET /diagnostics"] = error(500, "internal_error", INTERNAL)
    at = ok(page())
    assert [e.value for e in at.error] == [FAILED]
    assert INTERNAL not in words(at)


@pytest.mark.usefixtures("signed_in")
def test_an_offline_backend_is_explained(backend: FakeBackend) -> None:
    backend.down = True
    at = ok(page())
    assert "cannot be reached" in words(at)
    assert UNREACHABLE not in words(at)


@pytest.mark.usefixtures("signed_in")
def test_unknown_fields_from_the_server_are_never_shown(backend: FakeBackend) -> None:
    assert backend.diagnostics is not None
    backend.diagnostics |= {"projectId": "demo-findback-dev", "geminiKey": "secret-value"}
    text = words(ok(page()))
    assert "demo-findback-dev" not in text
    assert "secret-value" not in text


@pytest.mark.usefixtures("signed_in", "backend")
def test_the_sidebar_never_shows_diagnostics() -> None:
    """Owner decision (2026-12-19): a developer page, kept out of the menu for users."""
    at = ok(AppTest.from_file(str(APP), default_timeout=TIMEOUT).run())
    labels = [link.proto.label for link in at.sidebar.get("page_link")]
    assert "Diagnostics" not in labels
