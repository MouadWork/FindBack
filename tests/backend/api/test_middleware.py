"""Request ID, security headers, 500 fallback, Origin/CSRF guard and body limits."""

import asyncio
from collections.abc import Iterator

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from findback_backend.api.errors import install_error_handlers
from findback_backend.api.middleware import (
    DEFAULT_BODY_LIMIT,
    DESCRIBE_BODY_LIMIT,
    ITEM_BODY_LIMIT,
    PHOTO_BODY_LIMIT,
    BodyLimitMiddleware,
    OriginGuardMiddleware,
    RequestContextMiddleware,
    origin_of,
)

ALLOWED = "https://findback.example.edu"
PREFIX = "/api/v1"
APP_HEADERS = {"Authorization": "Bearer t", "X-FindBack-Client": "streamlit"}


def _app() -> FastAPI:
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(BodyLimitMiddleware, api_prefix=PREFIX)
    app.add_middleware(OriginGuardMiddleware, allowed_origins=(ALLOWED,))
    app.add_middleware(RequestContextMiddleware)

    @app.get(PREFIX + "/ok")
    def ok(request: Request) -> dict[str, str]:
        return {"requestId": request.state.request_id}

    @app.get(PREFIX + "/crash")
    def crash() -> None:
        raise RuntimeError("secret internal detail")

    @app.api_route(PREFIX + "/write", methods=["POST", "PUT", "PATCH", "DELETE"])
    async def write(request: Request) -> dict[str, int]:
        return {"size": len(await request.body())}

    @app.post(PREFIX + "/items")
    @app.put(PREFIX + "/items/{item_id}")
    @app.post(PREFIX + "/photos/check")
    @app.post(PREFIX + "/photos/redact")
    @app.post(PREFIX + "/photos/describe")
    async def item(request: Request) -> dict[str, int]:
        return {"size": len(await request.body())}

    return app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(_app(), raise_server_exceptions=False) as test_client:
        yield test_client


# --- Request ID, security headers, 500 ------------------------------------------------


def test_every_response_has_security_headers_and_a_fresh_request_id(client: TestClient) -> None:
    first = client.get(PREFIX + "/ok", headers={"X-Request-ID": "client-chosen"})
    second = client.get(PREFIX + "/nowhere")
    for response in (first, second):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["referrer-policy"] == "no-referrer"
    request_id = first.headers["x-request-id"]
    assert request_id != "client-chosen"  # never taken from the client
    assert len(request_id) == 32
    assert first.json() == {"requestId": request_id}
    assert second.json()["requestId"] == second.headers["x-request-id"] != request_id


def test_unhandled_errors_are_500_without_details(client: TestClient) -> None:
    response = client.get(PREFIX + "/crash")
    assert response.status_code == 500
    assert response.json() == {
        "code": "internal_error",
        "message": "Something went wrong.",
        "requestId": response.headers["x-request-id"],
    }
    assert "secret" not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_an_error_after_the_response_started_is_not_hidden() -> None:
    async def streaming_then_fail(scope: Scope, receive: Receive, send: Send) -> None:
        del scope, receive
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError("late")

    app = RequestContextMiddleware(streaming_then_fail)
    with pytest.raises(RuntimeError, match="late"):
        TestClient(app).get("/")


def test_non_http_scopes_pass_through() -> None:
    with TestClient(_app()) as test_client:  # lifespan scope goes through every middleware
        assert test_client.get(PREFIX + "/ok").status_code == 200


# --- Origin / CSRF guard --------------------------------------------------------------


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Referer": "https://evil.example/page"},
        {"Origin": ALLOWED, "Referer": "http://findback.example.edu/"},
        {"Origin": "https://findback.example.edu.evil.example"},
    ],
)
def test_foreign_origin_or_referer_is_refused_on_writes(
    client: TestClient, method: str, headers: dict[str, str]
) -> None:
    response = client.request(method, PREFIX + "/write", headers={**APP_HEADERS, **headers})
    assert (response.status_code, response.json()["code"]) == (403, "origin_rejected")


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": ALLOWED},
        {"Origin": "https://findback.example.edu:443"},
        {"Referer": ALLOWED + "/chats/1?x=y"},
    ],
)
def test_allowed_or_absent_origin_passes(client: TestClient, headers: dict[str, str]) -> None:
    response = client.post(PREFIX + "/write", headers={**APP_HEADERS, **headers})
    assert response.status_code == 200


def test_reads_are_not_origin_checked(client: TestClient) -> None:
    response = client.get(PREFIX + "/ok", headers={"Origin": "https://evil.example"})
    assert response.status_code == 200


def test_authorized_write_without_the_client_header_is_refused(client: TestClient) -> None:
    for headers in (
        {"Authorization": "Bearer t"},
        {"Authorization": "Bearer t", "X-FindBack-Client": "other"},
    ):
        response = client.post(PREFIX + "/write", headers=headers)
        assert (response.status_code, response.json()["code"]) == (403, "client_header_required")


def test_write_without_authorization_passes_the_guard(client: TestClient) -> None:
    """It reaches the route, where a signed-in route answers 401."""
    assert client.post(PREFIX + "/write").status_code == 200


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://a.example", "https://a.example"),
        ("https://a.example:443/x", "https://a.example"),
        ("http://localhost:8501", "http://localhost:8501"),
        ("HTTP://A.example:80", "http://a.example"),
        ("http://[::1]:8501/", "http://[::1]:8501"),
        ("null", None),
        ("javascript:alert(1)", None),
        ("https://", None),
        ("https://a.example:99999", None),
    ],
)
def test_origin_of(value: str, expected: str | None) -> None:
    assert origin_of(value) == expected


# --- Body limits ----------------------------------------------------------------------


def test_bodies_up_to_the_default_limit_pass(client: TestClient) -> None:
    response = client.post(PREFIX + "/write", content=b"x" * DEFAULT_BODY_LIMIT)
    assert response.json() == {"size": DEFAULT_BODY_LIMIT}


def test_bodies_over_the_default_limit_are_413(client: TestClient) -> None:
    response = client.post(PREFIX + "/write", content=b"x" * (DEFAULT_BODY_LIMIT + 1))
    assert (response.status_code, response.json()["code"]) == (413, "payload_too_large")
    assert response.headers["x-request-id"] == response.json()["requestId"]


def test_item_create_and_replace_have_the_larger_limit(client: TestClient) -> None:
    for method, path in (("POST", "/items"), ("PUT", "/items/abc")):
        ok = client.request(method, PREFIX + path, content=b"x" * ITEM_BODY_LIMIT)
        assert ok.json() == {"size": ITEM_BODY_LIMIT}
        big = client.request(method, PREFIX + path, content=b"x" * (ITEM_BODY_LIMIT + 1))
        assert big.status_code == 413


def test_other_item_paths_keep_the_default_limit() -> None:
    guard = BodyLimitMiddleware(_app(), api_prefix=PREFIX)
    assert guard.limit_for("PUT", PREFIX + "/items/abc/secret") == DEFAULT_BODY_LIMIT
    assert guard.limit_for("POST", PREFIX + "/items/abc/claims") == DEFAULT_BODY_LIMIT
    assert guard.limit_for("DELETE", PREFIX + "/items/abc") == DEFAULT_BODY_LIMIT
    assert guard.limit_for("PUT", PREFIX + "/items/abc") == ITEM_BODY_LIMIT


def test_only_the_two_photo_uploads_have_the_photo_limit(client: TestClient) -> None:
    assert PHOTO_BODY_LIMIT == 10 * 1024 * 1024 + 64 * 1024
    for path in ("/photos/check", "/photos/redact"):
        ok = client.post(PREFIX + path, content=b"x" * PHOTO_BODY_LIMIT)
        assert ok.json() == {"size": PHOTO_BODY_LIMIT}
        big = client.post(PREFIX + path, content=b"x" * (PHOTO_BODY_LIMIT + 1))
        assert (big.status_code, big.json()["code"]) == (413, "payload_too_large")
    guard = BodyLimitMiddleware(_app(), api_prefix=PREFIX)
    for method, path in (
        ("PUT", "/photos/check"),
        ("PUT", "/photos/describe"),
        ("POST", "/photos/describe/x"),
        ("POST", "/search/intent"),
        ("POST", "/ai/ownership-questions"),
        ("POST", "/items/abc/matches"),
        ("POST", "/photos/check/x"),
        ("POST", "/photos"),
    ):
        assert guard.limit_for(method, PREFIX + path) == DEFAULT_BODY_LIMIT


def test_photo_description_has_its_own_limit(client: TestClient) -> None:
    assert DESCRIBE_BODY_LIMIT == 512 * 1024
    path = PREFIX + "/photos/describe"
    assert client.post(path, content=b"x" * DESCRIBE_BODY_LIMIT).status_code == 200
    big = client.post(path, content=b"x" * (DESCRIBE_BODY_LIMIT + 1))
    assert (big.status_code, big.json()["code"]) == (413, "payload_too_large")


def test_streamed_bodies_without_length_are_counted(client: TestClient) -> None:
    def chunks() -> Iterator[bytes]:
        for _ in range(3):
            yield b"x" * (DEFAULT_BODY_LIMIT // 2)

    response = client.post(PREFIX + "/write", content=chunks())
    assert (response.status_code, response.json()["code"]) == (413, "payload_too_large")


def test_streamed_bodies_within_the_limit_pass(client: TestClient) -> None:
    def chunks() -> Iterator[bytes]:
        yield b"ab"
        yield b"cd"

    assert client.post(PREFIX + "/write", content=chunks()).json() == {"size": 4}


def test_malformed_content_length_is_400(client: TestClient) -> None:
    response = client.post(PREFIX + "/write", headers={"Content-Length": "12x"}, content=b"")
    assert (response.status_code, response.json()["code"]) == (400, "invalid_request")


def test_a_disconnect_while_reading_is_passed_on_uncounted() -> None:
    seen: list[str] = []

    async def reader(scope: Scope, receive: Receive, send: Send) -> None:
        del scope, send
        seen.append((await receive())["type"])

    async def disconnect() -> Message:
        return {"type": "http.disconnect"}

    async def ignore(message: Message) -> None:
        del message

    guard = BodyLimitMiddleware(reader, api_prefix=PREFIX)
    scope: Scope = {"type": "http", "method": "POST", "path": PREFIX + "/write", "headers": []}
    asyncio.run(guard(scope, disconnect, ignore))
    assert seen == ["http.disconnect"]


async def _guard_status(value: bytes) -> int:
    reached: list[bool] = []

    async def reader(scope: Scope, receive: Receive, send: Send) -> None:
        del scope, receive
        reached.append(True)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def empty() -> Message:
        return {"type": "http.request", "body": b""}

    sent: list[Message] = []

    async def collect(message: Message) -> None:
        sent.append(message)

    guard = BodyLimitMiddleware(reader, api_prefix=PREFIX)
    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": PREFIX + "/write",
        "headers": [(b"content-length", value)],
        "state": {},
    }
    await guard(scope, empty, collect)
    status: int = sent[0]["status"]
    assert reached == ([True] if status == 200 else [])
    return status


@pytest.mark.parametrize("value", ["\u00b2", "\u00b9", "\u00b3", "1\u00b2", "+5", " 5", "-1", ""])
def test_non_ascii_or_signed_content_length_is_400_not_500(value: str) -> None:
    """``"\u00b2".isdigit()`` is true but ``int()`` refuses it (audit minor 1)."""
    assert asyncio.run(_guard_status(value.encode("latin-1"))) == 400


@pytest.mark.parametrize("value", ["0", "12", str(DEFAULT_BODY_LIMIT)])
def test_ascii_content_length_within_the_limit_passes(value: str) -> None:
    assert asyncio.run(_guard_status(value.encode())) == 200


def test_ascii_content_length_over_the_limit_is_413() -> None:
    assert asyncio.run(_guard_status(str(DEFAULT_BODY_LIMIT + 1).encode())) == 413
