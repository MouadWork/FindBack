"""Error mapping (decisions P5-2, P5-3): status, code, fixed message, nothing leaked."""

from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from google.api_core.exceptions import (
    Aborted,
    DeadlineExceeded,
    InternalServerError,
    NotFound,
    PermissionDenied,
    ResourceExhausted,
    RetryError,
    ServiceUnavailable,
)
from pydantic import BaseModel

from findback_backend.api import errors
from findback_backend.api.errors import ApiError, install_error_handlers, kind_for_status
from findback_backend.policies.decision import DenyReason
from findback_backend.repositories.firestore_client import (
    DocumentExistsError,
    TransactionContentionError,
)
from findback_backend.services.errors import ServiceError
from findback_contracts.errors import ErrorCode

RULE_ID = "items.update.owner_only_rule_id"


class Body(BaseModel):
    name: str


def _app(raiser: Callable[[], None]) -> FastAPI:
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/boom")
    def boom() -> None:
        raiser()

    @app.post("/body")
    def body(payload: Body) -> Body:
        return payload

    return app


def _raise(exc: Exception) -> Callable[[], None]:
    def raiser() -> None:
        raise exc

    return raiser


@pytest.mark.parametrize(
    ("reason", "status", "code"),
    [
        (DenyReason.UNAUTHENTICATED, 401, "unauthenticated"),
        (DenyReason.NOT_FOUND, 404, "not_found"),
        (DenyReason.FORBIDDEN, 403, "forbidden"),
        (DenyReason.INVALID_STATE, 409, "invalid_state"),
        (DenyReason.INVALID_REQUEST, 400, "invalid_request"),
        (DenyReason.CLAIM_EXISTS, 409, "claim_exists"),
    ],
)
def test_every_deny_reason_has_its_status_and_code(
    reason: DenyReason, status: int, code: str
) -> None:
    app = _app(_raise(ServiceError(reason, RULE_ID)))
    response = TestClient(app).get("/boom")
    assert response.status_code == status
    assert response.json()["code"] == code
    assert RULE_ID not in response.text  # rule IDs are never sent (S5)


def test_every_deny_reason_is_mapped() -> None:
    assert set(errors.BY_REASON) == set(DenyReason)


@pytest.mark.parametrize(
    ("code", "status"),
    [
        (ErrorCode.IDEMPOTENCY_KEY_REQUIRED, 400),
        (ErrorCode.IDEMPOTENCY_KEY_REUSED, 422),
        (ErrorCode.THUMBNAIL_NOT_APPROVED, 422),
        (ErrorCode.THUMBNAIL_TOO_LARGE, 422),
        (ErrorCode.ID_OR_CARD_BLOCKED, 422),
        (ErrorCode.INVALID_IMAGE, 422),
        (ErrorCode.PHOTO_CHECK_INVALID, 422),
        (ErrorCode.CLAIM_EXISTS, 409),
        (ErrorCode.CONSENT_REQUIRED, 409),
        (ErrorCode.MATCHING_UNAVAILABLE, 503),
        (ErrorCode.TEMPORARILY_UNAVAILABLE, 503),
    ],
)
def test_named_service_codes_keep_their_code(code: ErrorCode, status: int) -> None:
    app = _app(_raise(ServiceError(DenyReason.INVALID_REQUEST, RULE_ID, code)))
    response = TestClient(app).get("/boom")
    assert (response.status_code, response.json()["code"]) == (status, code.value)
    assert RULE_ID not in response.text


def test_error_body_has_exactly_the_three_fields() -> None:
    response = TestClient(_app(_raise(ServiceError(DenyReason.FORBIDDEN, "x")))).get("/boom")
    assert response.json() == {
        "code": "forbidden",
        "message": "This action is not allowed.",
        "requestId": "",
    }


@pytest.mark.parametrize(
    "exc",
    [
        TransactionContentionError("aborted"),
        DeadlineExceeded("firestore internal detail"),  # type: ignore[no-untyped-call]
        ServiceUnavailable("firestore internal detail"),  # type: ignore[no-untyped-call]
    ],
)
def test_contention_and_firestore_outages_are_503_with_retry_after(exc: Exception) -> None:
    response = TestClient(_app(_raise(exc))).get("/boom")
    assert response.status_code == 503
    assert response.headers["retry-after"] == "1"
    assert response.json()["code"] == "temporarily_unavailable"
    assert "detail" not in response.text
    assert "aborted" not in response.text


def test_document_exists_is_409_conflict() -> None:
    response = TestClient(_app(_raise(DocumentExistsError("doc path")))).get("/boom")
    assert (response.status_code, response.json()["code"]) == (409, "conflict")
    assert "doc path" not in response.text


def test_api_error_keeps_its_headers() -> None:
    exc = ApiError(errors.UNAUTHENTICATED, {"WWW-Authenticate": "Bearer"})
    response = TestClient(_app(_raise(exc))).get("/boom")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_validation_errors_never_echo_the_input() -> None:
    client = TestClient(_app(_raise(RuntimeError())))
    marker = "do-not-echo-this-value-1234"
    for content in (f'{{"name": 5, "{marker}": 1}}', f'{{"name": "{marker}"'):
        response = client.post(
            "/body", content=content, headers={"content-type": "application/json"}
        )
        assert response.status_code == 422
        assert response.json() == {
            "code": "validation_failed",
            "message": "The request is not valid.",
            "requestId": "",
        }
        assert marker not in response.text


def test_unknown_route_and_wrong_method_use_the_error_format() -> None:
    client = TestClient(_app(_raise(RuntimeError())))
    missing = client.get("/nowhere")
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")
    wrong = client.delete("/boom")
    assert (wrong.status_code, wrong.json()["code"]) == (405, "method_not_allowed")
    assert wrong.headers["allow"] == "GET"


def test_framework_headers_other_than_allow_and_retry_after_are_dropped() -> None:
    from starlette.exceptions import HTTPException

    exc = HTTPException(409, headers={"X-Leak": "internal", "Retry-After": "5"})
    response = TestClient(_app(_raise(exc))).get("/boom")
    assert (response.status_code, response.json()["code"]) == (409, "conflict")
    assert "x-leak" not in response.headers
    assert response.headers["retry-after"] == "5"


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (429, "rate_limited"),
        (418, "invalid_request"),
        (502, "internal_error"),
        (413, "payload_too_large"),
    ],
)
def test_unlisted_statuses_fall_back_by_class(status: int, code: str) -> None:
    assert kind_for_status(status).code.value == code


def test_claim_exists_says_the_caller_already_claimed() -> None:
    exc = ServiceError(DenyReason.CLAIM_EXISTS, RULE_ID, ErrorCode.CLAIM_EXISTS)
    response = TestClient(_app(_raise(exc))).get("/boom")
    assert response.status_code == 409
    assert response.json()["code"] == "claim_exists"
    assert response.json()["message"] == "You have already claimed this item."


@pytest.mark.parametrize(
    "cause",
    [
        ServiceUnavailable("firestore internal detail"),  # type: ignore[no-untyped-call]
        DeadlineExceeded("firestore internal detail"),  # type: ignore[no-untyped-call]
        InternalServerError("firestore internal detail"),  # type: ignore[no-untyped-call]
        ResourceExhausted("firestore internal detail"),  # type: ignore[no-untyped-call]
        Aborted("firestore internal detail"),  # type: ignore[no-untyped-call]
    ],
)
def test_exhausted_firestore_retries_are_503(cause: Exception) -> None:
    exc = RetryError("Timeout of 300.0s exceeded", cause)  # type: ignore[no-untyped-call]
    response = TestClient(_app(_raise(exc))).get("/boom")
    assert response.status_code == 503
    assert response.headers["retry-after"] == "1"
    assert response.json()["code"] == "temporarily_unavailable"
    assert "300" not in response.text
    assert "internal detail" not in response.text


@pytest.mark.parametrize(
    "cause",
    [
        None,
        ValueError("secret value"),
        PermissionDenied("secret value"),  # type: ignore[no-untyped-call]
        NotFound("secret value"),  # type: ignore[no-untyped-call]
    ],
)
def test_other_exhausted_retries_stay_500(cause: Exception | None) -> None:
    exc = RetryError("Timeout of 300.0s exceeded", cause)  # type: ignore[no-untyped-call]
    response = TestClient(_app(_raise(exc))).get("/boom")
    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert "retry-after" not in response.headers
    assert "secret" not in response.text
    assert "300" not in response.text
