"""R6: development-only links are hidden in production.

Outside production the app shows the emulator's local sign-in and the Diagnostics page
(decision D9). In production it shows "Sign in with Google" (architecture section 5.1)
and has no Diagnostics page at all. The backend refuses both dev routes on its own; this
only stops the interface from offering them.
"""

from html import escape
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_frontend import routes
from findback_frontend.config import (
    API_URL_VAR,
    DEV_SIGN_IN_LABEL,
    ENV_VAR,
    GOOGLE_SIGN_IN_LABEL,
    FrontendConfig,
)
from findback_frontend.ui.components import (
    DEV_SIGN_IN_NOTE,
    DEV_SIGN_IN_TAG,
    GOOGLE_SIGN_IN_NOTE,
)
from findback_frontend.views.browse import CONSENT_LABEL
from findback_frontend.views.diagnostics import NOT_AVAILABLE
from findback_frontend.views.privacy import AI_FEATURES, AI_STATUS, DEMO_LIMITS, PRODUCTION_LIMITS
from tests.frontend.fake_backend import FakeBackend, auth_links, item

APP = Path(__file__).resolve().parents[2] / "src" / "findback_frontend" / "streamlit_app.py"
TIMEOUT = 30
PROD_API = "https://findback.example.edu"
GOOGLE_START = f"{PROD_API}/api/v1/auth/google/start"
DEV_LOGIN_PATH = "/api/v1/auth/dev/login"


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    fake = FakeBackend(items=[item("a", title="Red keys", type="found")])
    monkeypatch.setattr(session, "client_factory", fake.factory)
    return fake


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_VAR, "prod")
    monkeypatch.setenv(API_URL_VAR, PROD_API)


@pytest.fixture
def development(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_VAR, "dev")
    monkeypatch.delenv(API_URL_VAR, raising=False)


@pytest.fixture
def signed_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session, "session_token", lambda: "session-1")


def ok(at: AppTest) -> AppTest:
    assert not at.exception, [e.value for e in at.exception]
    return at


def app() -> AppTest:
    return ok(AppTest.from_file(str(APP), default_timeout=TIMEOUT).run())


def view(name: str, **query: str) -> AppTest:
    def script(module: str) -> None:
        import importlib

        importlib.import_module(module).render()

    at = AppTest.from_function(
        script, args=(f"findback_frontend.views.{name}",), default_timeout=TIMEOUT
    )
    for key, value in query.items():
        at.query_params[key] = value
    return ok(at.run())


def links(at: AppTest) -> list[str]:
    return auth_links(at) + [str(link.proto) for link in at.get("link_button")]


def sidebar_pages(at: AppTest) -> list[str]:
    return [link.proto.label for link in at.sidebar.get("page_link")]


def page_text(at: AppTest) -> str:
    parts = [str(element.proto) for element in at.get("html")]
    parts += links(at)
    return " ".join(parts)


# --- configuration --------------------------------------------------------------------------


def test_development_signs_in_with_the_local_demo() -> None:
    config = FrontendConfig(api_url="http://localhost:8000")
    assert config.dev_tools
    assert config.sign_in_label == DEV_SIGN_IN_LABEL
    assert config.sign_in_url == "http://localhost:8000" + DEV_LOGIN_PATH


def test_production_signs_in_with_google() -> None:
    config = FrontendConfig(api_url=PROD_API, production=True)
    assert not config.dev_tools
    assert config.sign_in_label == GOOGLE_SIGN_IN_LABEL
    assert config.sign_in_url == GOOGLE_START


@pytest.mark.usefixtures("production")
def test_production_has_no_diagnostics_page() -> None:
    assert routes.DIAGNOSTICS not in routes.pages()


@pytest.mark.usefixtures("development")
def test_development_keeps_the_diagnostics_page() -> None:
    assert routes.DIAGNOSTICS in routes.pages()


# --- the app shell ----------------------------------------------------------------------------


@pytest.mark.usefixtures("backend", "production")
def test_the_production_sidebar_hides_every_dev_link() -> None:
    at = app()
    assert "Diagnostics" not in sidebar_pages(at)
    assert "Browse items" in sidebar_pages(at)
    shown = links(at)
    assert any(GOOGLE_START in link and GOOGLE_SIGN_IN_LABEL in link for link in shown)
    assert not any(DEV_LOGIN_PATH in link or DEV_SIGN_IN_LABEL in link for link in shown)


@pytest.mark.usefixtures("backend", "development")
def test_the_development_sidebar_keeps_the_dev_links() -> None:
    at = app()
    assert "Diagnostics" not in sidebar_pages(at)  # reachable by address only
    assert routes.DIAGNOSTICS in routes.pages()
    assert any(DEV_LOGIN_PATH in link and DEV_SIGN_IN_LABEL in link for link in links(at))


@pytest.mark.usefixtures("production")
def test_a_refused_session_in_production_offers_google(
    backend: FakeBackend, signed_in: None
) -> None:
    del signed_in
    backend.user = None  # the backend refuses the session
    shown = links(app())
    assert any(GOOGLE_START in link for link in shown)
    assert not any(DEV_LOGIN_PATH in link for link in shown)


# --- pages with a sign-in gate ----------------------------------------------------------------


@pytest.mark.parametrize("page", ["report", "claims", "diagnostics"])
@pytest.mark.usefixtures("backend", "production")
def test_production_sign_in_gates_never_mention_the_local_demo(page: str) -> None:
    text = page_text(view(page))
    assert DEV_LOGIN_PATH not in text
    assert DEV_SIGN_IN_LABEL not in text
    assert "emulator" not in text


@pytest.mark.parametrize("page", ["report", "claims"])
@pytest.mark.usefixtures("backend", "production")
def test_production_sign_in_gates_offer_google(page: str) -> None:
    at = view(page)
    assert any(GOOGLE_START in link for link in links(at))
    assert GOOGLE_SIGN_IN_NOTE in page_text(at)


@pytest.mark.parametrize("page", ["report", "claims"])
@pytest.mark.usefixtures("backend", "development")
def test_development_sign_in_gates_keep_the_local_demo(page: str) -> None:
    at = view(page)
    assert any(DEV_LOGIN_PATH in link for link in links(at))
    assert DEV_SIGN_IN_NOTE in page_text(at)


@pytest.mark.parametrize("page", ["report", "claims"])
@pytest.mark.usefixtures("backend", "development")
def test_development_sign_in_card_is_tagged_as_development(page: str) -> None:
    assert escape(DEV_SIGN_IN_TAG) in page_text(view(page))


@pytest.mark.parametrize("page", ["report", "claims"])
@pytest.mark.usefixtures("backend", "production")
def test_production_sign_in_card_has_no_development_tag(page: str) -> None:
    text = page_text(view(page))
    assert "Development sign-in" not in text
    assert "fb-signin-ico" in text  # the card is shown


@pytest.mark.usefixtures("backend", "production")
def test_the_claim_form_on_an_item_page_offers_google_in_production() -> None:
    at = view("item_detail", id="a")  # a found item, seen by a guest
    assert "Sign in to claim this item." in page_text(at)
    shown = links(at)
    assert any(GOOGLE_START in link and GOOGLE_SIGN_IN_LABEL in link for link in shown)
    assert not any(DEV_LOGIN_PATH in link or DEV_SIGN_IN_LABEL in link for link in shown)


@pytest.mark.usefixtures("backend", "development")
def test_the_claim_form_on_an_item_page_keeps_the_local_demo_in_development() -> None:
    shown = links(view("item_detail", id="a"))
    assert any(DEV_LOGIN_PATH in link and DEV_SIGN_IN_LABEL in link for link in shown)


@pytest.mark.usefixtures("backend", "production")
def test_the_production_privacy_page_does_not_describe_the_emulator_demo() -> None:
    at = view("privacy")
    text = page_text(at)
    assert escape(PRODUCTION_LIMITS) in text
    assert "emulator" not in text
    assert at.warning[0].value == AI_STATUS


@pytest.mark.usefixtures("backend", "development")
def test_the_development_privacy_page_describes_the_local_demo() -> None:
    assert escape(DEMO_LIMITS) in page_text(view("privacy"))


def test_the_privacy_page_names_the_real_consent_box() -> None:
    assert f"\u201c{CONSENT_LABEL}\u201d" in AI_FEATURES
    assert "unticked again after every search" in AI_FEATURES
    assert "never the original" in AI_FEATURES


@pytest.mark.usefixtures("production", "signed_in")
def test_the_diagnostics_page_never_asks_a_production_server(backend: FakeBackend) -> None:
    at = view("diagnostics")
    assert [i.value for i in at.info] == [NOT_AVAILABLE]
    assert not [r for r in backend.requests if r.url.path.endswith("/diagnostics")]
