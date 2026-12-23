"""R6: development-only links are hidden in production.

Every environment signs in on the backend's own page (``/auth/login``), which offers email
accounts and, where it is configured, Google. Outside production the app also has the
Diagnostics page (decision D9). The backend refuses the dev routes in production on its own;
this only stops the interface from offering them.
"""

from html import escape
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_frontend import routes
from findback_frontend.config import (
    API_URL_VAR,
    ENV_VAR,
    INTERNAL_URL_VAR,
    REGISTER_LABEL,
    SIGN_IN_LABEL,
    ConfigError,
    FrontendConfig,
    load_config,
)
from findback_frontend.ui.components import SIGN_IN_NOTE
from findback_frontend.views.diagnostics import NOT_AVAILABLE
from findback_frontend.views.privacy import DEMO_LIMITS
from tests.frontend.fake_backend import FakeBackend, auth_links, item

APP = Path(__file__).resolve().parents[2] / "src" / "findback_frontend" / "streamlit_app.py"
TIMEOUT = 30
PROD_API = "https://findback.example.edu"
LOGIN_PATH = "/api/v1/auth/login"
REGISTER_PATH = "/api/v1/auth/register"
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


@pytest.mark.parametrize(
    ("api", "production"), [("http://localhost:8000", False), (PROD_API, True)]
)
def test_every_environment_signs_in_on_the_backends_page(api: str, production: bool) -> None:
    config = FrontendConfig(api_url=api, production=production)
    assert config.dev_tools is not production
    assert config.sign_in_url == api + LOGIN_PATH
    assert config.register_url == api + REGISTER_PATH


@pytest.mark.usefixtures("production")
def test_the_server_may_call_the_api_on_the_same_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load_config().server_url == PROD_API
    monkeypatch.setenv(INTERNAL_URL_VAR, "http://127.0.0.1:8000")
    config = load_config()
    assert config.server_url == "http://127.0.0.1:8000"
    assert config.sign_in_url == PROD_API + LOGIN_PATH  # the browser never gets it
    monkeypatch.setenv(INTERNAL_URL_VAR, "http://10.0.0.5:8000")
    with pytest.raises(ConfigError, match="loopback"):
        load_config()


@pytest.mark.usefixtures("production")
def test_production_has_no_diagnostics_page() -> None:
    assert routes.DIAGNOSTICS not in routes.pages()


@pytest.mark.usefixtures("development")
def test_development_keeps_the_diagnostics_page() -> None:
    assert routes.DIAGNOSTICS in routes.pages()


# --- the app shell ----------------------------------------------------------------------------


@pytest.mark.parametrize("environment", ["production", "development"])
@pytest.mark.usefixtures("backend")
def test_the_sidebar_offers_sign_in_and_registration(
    environment: str, request: pytest.FixtureRequest
) -> None:
    request.getfixturevalue(environment)
    at = app()
    assert "Browse items" in sidebar_pages(at)
    assert "Diagnostics" not in sidebar_pages(at)  # outside production: by address only
    shown = links(at)
    assert any(LOGIN_PATH in link and SIGN_IN_LABEL in link for link in shown)
    assert any(REGISTER_PATH in link and REGISTER_LABEL in link for link in shown)
    assert not any(DEV_LOGIN_PATH in link for link in shown)


@pytest.mark.usefixtures("production", "signed_in")
def test_a_refused_session_offers_sign_in(backend: FakeBackend) -> None:
    backend.user = None  # the backend refuses the session
    assert any(PROD_API + LOGIN_PATH in link for link in links(app()))


# --- pages with a sign-in gate ----------------------------------------------------------------


@pytest.mark.parametrize("page", ["report", "claims"])
@pytest.mark.usefixtures("backend", "production")
def test_sign_in_gates_offer_both_and_never_mention_the_emulator(page: str) -> None:
    text = page_text(view(page))
    assert SIGN_IN_NOTE in text
    assert PROD_API + LOGIN_PATH in text
    assert PROD_API + REGISTER_PATH in text
    assert DEV_LOGIN_PATH not in text
    assert "emulator" not in text


@pytest.mark.usefixtures("backend", "production")
def test_the_claim_form_on_an_item_page_offers_sign_in() -> None:
    at = view("item_detail", id="a")  # a found item, seen by a guest
    assert "Sign in to claim this item." in page_text(at)
    assert any(PROD_API + LOGIN_PATH in link for link in links(at))


@pytest.mark.usefixtures("backend", "production")
def test_the_production_privacy_page_does_not_describe_the_emulator_demo() -> None:
    assert "emulator" not in page_text(view("privacy"))


@pytest.mark.usefixtures("backend", "development")
def test_the_development_privacy_page_describes_the_local_demo() -> None:
    assert escape(DEMO_LIMITS) in page_text(view("privacy"))


@pytest.mark.usefixtures("production", "signed_in")
def test_the_diagnostics_page_never_asks_a_production_server(backend: FakeBackend) -> None:
    at = view("diagnostics")
    assert [i.value for i in at.info] == [NOT_AVAILABLE]
    assert not [r for r in backend.requests if r.url.path.endswith("/diagnostics")]
