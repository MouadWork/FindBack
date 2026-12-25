"""The dev login router over HTTP (api/routers/auth_dev.py), with fake Firebase parts.

The real chain (emulator signInWithIdp, firebase-admin, /me) is in
tests/backend/integration/test_dev_login_sessions.py.
"""

import base64
import json
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlencode

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from findback_backend.api.middleware import OriginGuardMiddleware
from findback_backend.api.routers.auth_dev import DEMO_PEOPLE
from findback_backend.auth.sessions import (
    AuthUnavailableError,
    RecentLoginRequiredError,
    SessionIssuer,
    SessionRejectedError,
)
from findback_backend.main import create_app
from findback_backend.settings import AUTH_EMULATOR_VAR, Environment
from scripts.seed_demo_data import ACCOUNTS
from tests._factories import settings_for
from tests.fakes.actors import FakeVerifier
from tests.fakes.clock import FakeClock
from tests.fakes.firebase import COOKIE, START_MS, FakeFirebase

LOGIN = "/api/v1/auth/dev/login"
EMAIL_FORMS = [f"/api/v1/auth/{name}" for name in ("login", "register", "reset")]
FRONTEND = "http://localhost:8501"
BACKEND = "http://localhost:8000"
FORM = {"display_name": "Amine", "email": "amine@example.edu"}
FORM_TYPE = {"Content-Type": "application/x-www-form-urlencoded"}


def app_for(env: Environment, firebase: FakeFirebase) -> FastAPI:
    settings = settings_for(env)
    issuer = SessionIssuer(
        firebase, firebase, ttl_seconds=settings.session_ttl_seconds, clock=FakeClock(START_MS)
    )
    return create_app(settings, verifier=FakeVerifier([]), session_issuer=issuer)


@pytest.fixture(params=[Environment.DEV, Environment.TEST], ids=lambda env: env.value)
def env(request: pytest.FixtureRequest) -> Environment:
    request.getfixturevalue("emulator_env")
    value: Environment = request.param
    return value


@pytest.fixture
def firebase() -> FakeFirebase:
    return FakeFirebase()


@pytest.fixture
def client(env: Environment, firebase: FakeFirebase) -> Iterator[TestClient]:
    with TestClient(app_for(env, firebase), follow_redirects=False) as test_client:
        yield test_client


def post(client: TestClient, form: dict[str, str] | None = None, /, **headers: str) -> Any:
    body = urlencode(FORM if form is None else form)
    return client.post(LOGIN, content=body, headers={**FORM_TYPE, **headers})


def payload_of(token: str) -> dict[str, Any]:
    part = token.split(".")[1]
    data: dict[str, Any] = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    return data


# --- the page -------------------------------------------------------------------------


def test_login_page_is_a_locked_down_form(client: TestClient) -> None:
    response = client.get(LOGIN)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    csp = response.headers["content-security-policy"]
    assert "default-src 'none'" in csp
    assert f"form-action 'self' {FRONTEND};" in csp
    assert "frame-ancestors 'none'" in csp
    assert "script-src" not in csp
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    page = response.text
    assert f'<form method="post" action="{LOGIN}">' in page
    assert 'name="display_name"' in page
    assert 'name="email"' in page
    assert "<script" not in page


def test_the_page_is_branded_and_says_it_is_a_development_sign_in(client: TestClient) -> None:
    """The redesigned page (2026-12-19): FindBack branding, never mistaken for Google.

    Everything is inline: the CSP allows no image, font, script or style sheet request.
    """
    page = client.get(LOGIN).text
    assert "<title>Sign in · FindBack (development)</title>" in page
    assert "Welcome back" in page
    # Owner decision (2026-12-22): no development badge or emulator note on the page.
    assert "Development sign-in" not in page
    assert "Emulator only" not in page
    assert "Google" not in page.replace("uses Google sign-in", "")  # no fake Google button
    assert f'href="{FRONTEND}/"' in page  # "Back to FindBack" and the logo
    for request in ("<script", "<img", "<link", "@import", "url(", "src="):
        assert request not in page
    assert 'name="viewport"' in page


def test_the_demo_people_of_the_seed_script_need_one_click(client: TestClient) -> None:
    assert [(person.name, person.email) for person in ACCOUNTS] == list(DEMO_PEOPLE)
    page = client.get(LOGIN).text
    for name, email in DEMO_PEOPLE:
        assert f'name="display_name" value="{name}"' in page
        response = post(client, {"display_name": name, "email": email})
        assert response.status_code == 303
        assert "findback_session=" in response.headers["set-cookie"]


def test_an_error_is_shown_in_the_styled_alert(client: TestClient) -> None:
    response = post(client, {"display_name": "   ", "email": "amine@example.edu"}, Origin=BACKEND)
    assert response.status_code == 400
    assert '<p class="error" role="alert">' in response.text
    assert "Enter a display name" in response.text


def test_the_page_lets_the_sign_in_redirect_reach_the_frontend_and_nothing_else(
    client: TestClient,
) -> None:
    """Regression (real Chrome, 2026-12-17): ``form-action 'self'`` blocked the 303.

    Browsers check ``form-action`` against the redirect that follows the post, so the
    frontend origin must be listed. No wildcard and no other origin may be.
    """
    csp = client.get(LOGIN).headers["content-security-policy"]
    (directive,) = [part.strip() for part in csp.split(";") if "form-action" in part]
    assert directive.split() == ["form-action", "'self'", FRONTEND]
    redirect = post(client, Origin=BACKEND)
    assert redirect.status_code == 303
    assert redirect.headers["location"].startswith(FRONTEND + "/")


def test_an_invalid_form_page_keeps_the_same_policy(client: TestClient) -> None:
    response = post(client, {"display_name": "", "email": "not-an-email"}, Origin=BACKEND)
    assert response.status_code == 400
    csp = response.headers["content-security-policy"]
    assert f"form-action 'self' {FRONTEND};" in csp


def test_login_page_lets_the_browser_send_its_own_origin(client: TestClient) -> None:
    """Under the global no-referrer policy a browser posts the form with ``Origin: null``.

    The page alone opts into ``same-origin`` (a meta tag); the header stays ``no-referrer``.
    """
    response = client.get(LOGIN)
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.text.count('<meta name="referrer" content="same-origin">') == 1
    assert "unsafe-url" not in response.text
    assert "no-referrer-when-downgrade" not in response.text


def test_only_the_login_page_relaxes_the_referrer_policy(client: TestClient) -> None:
    for response in (client.get("/api/v1/health"), post(client, Origin=BACKEND)):
        assert response.headers["referrer-policy"] == "no-referrer"
        assert 'name="referrer"' not in response.text


# --- signing in -----------------------------------------------------------------------


def test_sign_in_sets_the_session_cookie_and_redirects_to_the_frontend(
    client: TestClient, firebase: FakeFirebase
) -> None:
    response = post(client)
    assert response.status_code == 303
    assert response.headers["location"] == f"{FRONTEND}/"
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"findback_session={COOKIE};")
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Path=/" in cookie
    assert "Secure" not in cookie  # http://localhost in dev/test
    assert "Domain" not in cookie
    assert firebase.created == [
        ("firebase.id.token", settings_for(Environment.TEST).session_ttl_seconds)
    ]
    (google_token,) = firebase.google_tokens
    claims = payload_of(google_token)
    assert (claims["email"], claims["name"]) == ("amine@example.edu", "Amine")
    assert google_token.endswith(".")  # unsigned


def test_email_is_normalised_before_the_token_is_built(
    client: TestClient, firebase: FakeFirebase
) -> None:
    response = post(client, {"display_name": " Amine ", "email": " Amine@Example.EDU "})
    assert response.status_code == 303
    claims = payload_of(firebase.google_tokens[0])
    assert (claims["email"], claims["name"]) == ("amine@example.edu", "Amine")


@pytest.mark.parametrize(
    "failure",
    [SessionRejectedError("disabled"), RecentLoginRequiredError("stale")],
    ids=lambda e: type(e).__name__,
)
def test_refused_sign_in_redirects_with_a_fixed_code_and_no_cookie(
    env: Environment, failure: Exception
) -> None:
    with TestClient(app_for(env, FakeFirebase(failure)), follow_redirects=False) as client:
        response = post(client)
    assert response.status_code == 303
    assert response.headers["location"] == f"{FRONTEND}/?signin=failed"
    assert "set-cookie" not in response.headers


def test_auth_outage_is_503_with_retry_after_and_no_cookie(env: Environment) -> None:
    firebase = FakeFirebase(AuthUnavailableError("down"))
    with TestClient(app_for(env, firebase), follow_redirects=False) as client:
        response = post(client)
    assert response.status_code == 503
    assert response.json()["code"] == "temporarily_unavailable"
    assert response.headers["retry-after"] == "1"
    assert "set-cookie" not in response.headers
    assert "down" not in response.text


# --- invalid forms --------------------------------------------------------------------


def test_invalid_form_is_shown_again_with_escaped_values(
    client: TestClient, firebase: FakeFirebase
) -> None:
    form = {"display_name": '<script>alert("x")</script>', "email": '"><img src=x onerror=1>'}
    response = post(client, form)
    assert response.status_code == 400
    assert response.headers["content-type"].startswith("text/html")
    assert "default-src 'none'" in response.headers["content-security-policy"]
    page = response.text
    assert "<script>" not in page
    assert "<img" not in page
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in page
    assert 'value="&quot;&gt;&lt;img src=x onerror=1&gt;"' in page
    assert "Enter an email address" in page
    assert firebase.google_tokens == []
    assert "set-cookie" not in response.headers


def test_invalid_display_name_is_reported(client: TestClient, firebase: FakeFirebase) -> None:
    response = post(client, {"display_name": "   ", "email": "amine@example.edu"})
    assert response.status_code == 400
    assert "Enter a display name" in response.text
    assert firebase.google_tokens == []


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (urlencode(FORM), "application/json"),
        (urlencode(FORM), "multipart/form-data; boundary=x"),
        (json.dumps(FORM), "application/json"),
        (urlencode({"email": "amine@example.edu"}), FORM_TYPE["Content-Type"]),
        (urlencode({**FORM, "admin": "1"}), FORM_TYPE["Content-Type"]),
        (urlencode(FORM) + "&email=mouad%40example.edu", FORM_TYPE["Content-Type"]),
        ("display_name=Amine&email", FORM_TYPE["Content-Type"]),
        ("", FORM_TYPE["Content-Type"]),
    ],
)
def test_malformed_requests_are_refused(
    client: TestClient, firebase: FakeFirebase, body: str, content_type: str
) -> None:
    response = client.post(LOGIN, content=body, headers={"Content-Type": content_type})
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_request"
    assert firebase.google_tokens == []


def test_non_utf8_form_is_refused(client: TestClient, firebase: FakeFirebase) -> None:
    response = client.post(LOGIN, content=b"display_name=\xff&email=a", headers=FORM_TYPE)
    assert response.status_code == 400
    assert firebase.google_tokens == []


def test_missing_content_type_is_refused(client: TestClient) -> None:
    response = client.post(LOGIN, content=urlencode(FORM))
    assert response.status_code == 400


def test_content_type_parameters_are_accepted(client: TestClient) -> None:
    response = post(client, **{"Content-Type": "Application/X-WWW-Form-Urlencoded; charset=utf-8"})
    assert response.status_code == 303


# --- Origin handling (P6-7) -----------------------------------------------------------


@pytest.mark.parametrize("origin", [BACKEND, FRONTEND])
def test_form_posted_from_the_backend_or_frontend_origin_is_accepted(
    client: TestClient, origin: str
) -> None:
    assert post(client, Origin=origin).status_code == 303
    assert post(client, Referer=f"{origin}{LOGIN}").status_code == 303


def test_a_browser_post_from_the_login_page_signs_in(
    client: TestClient, firebase: FakeFirebase
) -> None:
    """What a browser sends from the page under ``same-origin``: its origin and page URL."""
    response = post(client, Origin=BACKEND, Referer=f"{BACKEND}{LOGIN}")
    assert response.status_code == 303
    assert response.headers["location"] == f"{FRONTEND}/"
    assert response.headers["set-cookie"].startswith(f"findback_session={COOKIE};")
    assert len(firebase.google_tokens) == 1


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "null", "Referer": f"{BACKEND}{LOGIN}"},
        {"Origin": BACKEND, "Referer": "https://evil.example/login"},
        {"Origin": "https://evil.example", "Referer": f"{BACKEND}{LOGIN}"},
    ],
)
def test_one_bad_origin_header_is_enough_to_refuse(
    client: TestClient, firebase: FakeFirebase, headers: dict[str, str]
) -> None:
    response = post(client, **headers)
    assert response.status_code == 403
    assert response.json()["code"] == "origin_rejected"
    assert firebase.google_tokens == []


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Origin": "http://localhost:8001"},
        {"Referer": "https://evil.example/login"},
    ],
)
def test_cross_site_login_is_refused_before_signing_in(
    client: TestClient, firebase: FakeFirebase, headers: dict[str, str]
) -> None:
    response = post(client, **headers)
    assert response.status_code == 403
    assert response.json()["code"] == "origin_rejected"
    assert firebase.google_tokens == []


def test_backend_origin_is_allowed_on_the_dev_login_path_only(client: TestClient) -> None:
    response = client.post(
        "/api/v1/reports", json={}, headers={"Origin": BACKEND, "Authorization": "Bearer x"}
    )
    assert response.status_code == 403
    assert response.json()["code"] == "origin_rejected"


# --- second line of defence -----------------------------------------------------------


def test_route_answers_404_if_the_emulator_variable_disappears(
    env: Environment, firebase: FakeFirebase, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = app_for(env, firebase)
    monkeypatch.delenv(AUTH_EMULATOR_VAR)
    with TestClient(app, follow_redirects=False) as client:
        assert client.get(LOGIN).status_code == 404
        assert post(client).status_code == 404
    assert firebase.google_tokens == []


def origin_guard_options(app: FastAPI) -> dict[str, Any]:
    name = OriginGuardMiddleware.__name__
    (guard,) = [m for m in app.user_middleware if getattr(m.cls, "__name__", "") == name]
    return dict(guard.kwargs)


def test_the_production_origin_guard_adds_the_backend_for_the_email_forms_only() -> None:
    options = origin_guard_options(create_app(settings_for(Environment.PROD)))
    own = ("https://api.findback.example.edu",)
    assert options["extra_origins"] == dict.fromkeys(EMAIL_FORMS, own)  # no dev login
    assert options["allowed_origins"] == ("https://findback.example.edu",)


def test_the_emulator_origin_guard_also_adds_the_dev_login(
    env: Environment, firebase: FakeFirebase
) -> None:
    options = origin_guard_options(app_for(env, firebase))
    assert options["extra_origins"] == dict.fromkeys([*EMAIL_FORMS, LOGIN], (BACKEND,))
