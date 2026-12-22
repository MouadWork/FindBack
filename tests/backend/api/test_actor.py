"""Bearer-token authentication and the auth-first route class (P5-1, P5-4).

FastAPI 0.166 decodes a JSON body before it solves dependencies. These tests show
that with a plain route malformed JSON really does get 422 before authentication,
and that ``ApiRoute`` answers 401 first.
"""

import pytest
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel

from findback_backend.api.actor import (
    ApiRoute,
    CurrentActor,
    RejectAllVerifier,
    authenticate,
    bearer_token,
    require_actor,
    requires_actor,
)
from findback_backend.api.errors import install_error_handlers
from findback_backend.domain.actor import Actor
from tests.fakes.actors import FakeVerifier, auth_headers, token_for

ALICE = Actor.create("alice-uid", "alice@example.edu")
JSON = {"content-type": "application/json"}


class Body(BaseModel):
    name: str


def _app(route_class: type[ApiRoute] | None, verifier: FakeVerifier) -> FastAPI:
    app = FastAPI()
    install_error_handlers(app)
    app.state.verifier = verifier
    router = APIRouter(route_class=route_class) if route_class else APIRouter()

    @router.post("/echo")
    def echo(body: Body, actor: CurrentActor) -> dict[str, str]:
        return {"name": body.name, "uid": actor.uid, "displayName": actor.display_name}

    @router.get("/open")
    def open_route() -> dict[str, str]:
        return {"ok": "yes"}

    app.include_router(router)
    return app


def test_plain_fastapi_route_parses_malformed_json_before_authentication() -> None:
    """Control: the behaviour ApiRoute exists to prevent."""
    client = TestClient(_app(None, FakeVerifier([ALICE])))
    response = client.post("/echo", content='{"name": ', headers=JSON)
    assert response.status_code == 422


@pytest.mark.parametrize("body", ['{"name": ', '{"name": 5}', '{"other": 1}', "[]", ""])
def test_api_route_refuses_unauthenticated_requests_before_reading_the_body(body: str) -> None:
    verifier = FakeVerifier([ALICE])
    client = TestClient(_app(ApiRoute, verifier))
    response = client.post("/echo", content=body, headers=JSON)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert verifier.calls == 0  # no token: the verifier is not even asked


def test_authenticated_malformed_json_is_422() -> None:
    client = TestClient(_app(ApiRoute, FakeVerifier([ALICE])))
    response = client.post("/echo", content='{"name": ', headers={**JSON, **auth_headers(ALICE)})
    assert (response.status_code, response.json()["code"]) == (422, "validation_failed")


def test_authenticated_valid_request_reaches_the_route_with_a_clean_name() -> None:
    verifier = FakeVerifier([ALICE])
    client = TestClient(_app(ApiRoute, verifier))
    response = client.post("/echo", json={"name": "x"}, headers=auth_headers(ALICE))
    assert response.status_code == 200
    assert response.json() == {"name": "x", "uid": "alice-uid", "displayName": "alice"}
    assert verifier.calls == 1  # authenticated once, reused by the dependency


def test_unknown_token_is_401() -> None:
    client = TestClient(_app(ApiRoute, FakeVerifier([ALICE])))
    headers = {"Authorization": "Bearer test-id-token:mallory"}
    assert client.post("/echo", json={"name": "x"}, headers=headers).status_code == 401


def test_routes_without_require_actor_are_not_wrapped() -> None:
    client = TestClient(_app(ApiRoute, FakeVerifier([])))
    assert client.get("/open").json() == {"ok": "yes"}


def test_nested_require_actor_is_detected() -> None:
    async def nested(actor: CurrentActor) -> str:
        return actor.uid

    router = APIRouter(route_class=ApiRoute)

    @router.get("/nested")
    def nested_route(uid: str = Depends(nested)) -> dict[str, str]:
        return {"uid": uid}

    route = router.routes[0]
    assert isinstance(route, ApiRoute)
    assert requires_actor(route.dependant)
    app = FastAPI()
    install_error_handlers(app)
    app.state.verifier = FakeVerifier([ALICE])
    app.include_router(router)
    client = TestClient(app)
    assert client.get("/nested").status_code == 401
    assert client.get("/nested", headers=auth_headers(ALICE)).json() == {"uid": "alice-uid"}


def test_reject_all_verifier_refuses_every_token() -> None:
    verifier = RejectAllVerifier()
    for token in (token_for(ALICE), "a", "x" * 4096):
        assert verifier.verify(token) is None


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, None),
        ("Bearer abc", "abc"),
        ("bearer  abc ", "abc"),
        ("Basic abc", None),
        ("Bearer ", None),
        ("Bearer", None),
        ("Bearer " + "x" * 4097, None),
        ("Bearer " + "x" * 4096, "x" * 4096),
    ],
)
def test_bearer_token_parsing(header: str | None, expected: str | None) -> None:
    headers = [] if header is None else [(b"authorization", header.encode())]
    request = Request({"type": "http", "headers": headers, "method": "GET", "path": "/"})
    assert bearer_token(request) == expected


def test_cookies_are_never_used_for_authentication() -> None:
    client = TestClient(_app(ApiRoute, FakeVerifier([ALICE])))
    client.cookies.set("__session", token_for(ALICE))
    assert client.post("/echo", json={"name": "x"}).status_code == 401


def test_a_verifier_returning_a_non_actor_is_refused() -> None:
    class Odd:
        def verify(self, token: str) -> object:
            return {"uid": token}

    app = FastAPI()
    install_error_handlers(app)
    app.state.verifier = Odd()

    @app.get("/me")
    async def me(request: Request) -> dict[str, str]:
        return {"uid": (await authenticate(request)).uid}

    response = TestClient(app).get("/me", headers={"Authorization": "Bearer t"})
    assert response.status_code == 401


def test_require_actor_reuses_the_stored_actor() -> None:
    app = FastAPI()
    install_error_handlers(app)
    verifier = FakeVerifier([ALICE])
    app.state.verifier = verifier

    @app.get("/twice")
    async def twice(request: Request) -> dict[str, bool]:
        first = await require_actor(request)
        second = await require_actor(request)
        return {"same": first is second}

    response = TestClient(app).get("/twice", headers=auth_headers(ALICE))
    assert response.json() == {"same": True}
    assert verifier.calls == 1
