"""Browser hardening headers (docs/security.md IV-6).

Every API response is refused framing and gets a restrictive Content-Security-Policy,
unless the route set its own (the dev login page) or it is the dev-only API docs page.
HSTS is sent only when the backend's public URL is HTTPS (production settings).
"""

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.testclient import TestClient

from findback_backend.api.middleware import (
    DEFAULT_CSP,
    HSTS_VALUE,
    RequestContextMiddleware,
)
from findback_backend.main import DOCS_PATH, create_app
from findback_backend.settings import Environment
from tests._factories import settings_for

OWN_CSP = "default-src 'none'; style-src 'unsafe-inline'"


def _app(*, hsts: bool = False, csp_exempt_paths: tuple[str, ...] = ()) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(RequestContextMiddleware, hsts=hsts, csp_exempt_paths=csp_exempt_paths)

    @app.get("/json")
    def json_route() -> dict[str, str]:
        return {"ok": "yes"}

    @app.get("/page")
    def page() -> HTMLResponse:
        return HTMLResponse("<p>hi</p>", headers={"Content-Security-Policy": OWN_CSP})

    @app.get("/sneaky")
    def sneaky() -> HTMLResponse:
        return HTMLResponse(
            "x", headers={"Strict-Transport-Security": "max-age=1", "X-Frame-Options": "ALLOW"}
        )

    @app.get("/exempt")
    def exempt() -> dict[str, str]:
        return {}

    return app


@pytest.fixture
def plain() -> Iterator[TestClient]:
    with TestClient(_app(csp_exempt_paths=("/exempt",))) as client:
        yield client


def test_every_response_refuses_framing_and_gets_the_default_csp(plain: TestClient) -> None:
    for path in ("/json", "/missing"):
        response = plain.get(path)
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["content-security-policy"] == DEFAULT_CSP
        assert "strict-transport-security" not in response.headers


def test_a_route_with_its_own_csp_keeps_it(plain: TestClient) -> None:
    response = plain.get("/page")
    assert response.headers.get_list("content-security-policy") == [OWN_CSP]


def test_an_exempt_path_gets_no_csp_but_still_refuses_framing(plain: TestClient) -> None:
    response = plain.get("/exempt")
    assert "content-security-policy" not in response.headers
    assert response.headers["x-frame-options"] == "DENY"


def test_routes_cannot_weaken_framing_or_hsts() -> None:
    with TestClient(_app()) as client:
        response = client.get("/sneaky")
    assert response.headers.get_list("x-frame-options") == ["DENY"]
    assert "strict-transport-security" not in response.headers
    with TestClient(_app(hsts=True)) as client:
        response = client.get("/sneaky")
    assert response.headers.get_list("strict-transport-security") == [HSTS_VALUE]


def test_production_settings_send_hsts() -> None:
    app = create_app(settings_for(Environment.PROD))  # public URL is https://
    with TestClient(app) as client:
        response = client.get("/api/v1/health")
    assert response.headers["strict-transport-security"] == HSTS_VALUE
    assert response.headers["content-security-policy"] == DEFAULT_CSP


@pytest.mark.usefixtures("emulator_env")
def test_local_http_settings_send_no_hsts_and_keep_the_docs_page_usable() -> None:
    app = create_app(settings_for(Environment.DEV))  # http://localhost
    with TestClient(app) as client:
        health = client.get("/api/v1/health")
        docs = client.get(DOCS_PATH)
    assert "strict-transport-security" not in health.headers
    assert health.headers["content-security-policy"] == DEFAULT_CSP
    assert docs.status_code == 200
    assert "content-security-policy" not in docs.headers
    assert docs.headers["x-frame-options"] == "DENY"
