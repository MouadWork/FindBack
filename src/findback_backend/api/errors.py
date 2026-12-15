"""Domain and framework errors -> HTTP status and ``ErrorResponse`` (decisions P5-2, P5-3).

Every error body is ``{"code", "message", "requestId"}``. Messages are fixed texts:
an error never echoes request input, a policy rule ID (audit note S5) or a
Firestore message. Rule IDs and exception details go to the server log only.

Unhandled exceptions are turned into ``500 internal_error`` by
``api.middleware.RequestContextMiddleware``, not here, so that the response still
carries the request ID and the security headers.
"""

import logging
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from google.api_core.exceptions import (
    Aborted,
    DeadlineExceeded,
    InternalServerError,
    ResourceExhausted,
    RetryError,
    ServiceUnavailable,
)
from starlette.exceptions import HTTPException as StarletteHTTPException

from findback_backend.auth.sessions import AuthUnavailableError
from findback_backend.policies.decision import DenyReason
from findback_backend.repositories.firestore_client import (
    DocumentExistsError,
    TransactionContentionError,
)
from findback_backend.services.errors import ServiceError
from findback_contracts.errors import ErrorCode, ErrorResponse

logger = logging.getLogger("findback.api")

RETRY_AFTER_SECONDS = "1"
REQUEST_ID_STATE = "request_id"


@dataclass(frozen=True)
class ErrorKind:
    """One public error: its status, its code and the fixed message sent with it."""

    status: int
    code: ErrorCode
    message: str


UNAUTHENTICATED = ErrorKind(401, ErrorCode.UNAUTHENTICATED, "Sign-in required.")
FORBIDDEN = ErrorKind(403, ErrorCode.FORBIDDEN, "This action is not allowed.")
NOT_FOUND = ErrorKind(404, ErrorCode.NOT_FOUND, "Not found.")
INVALID_STATE = ErrorKind(
    409, ErrorCode.INVALID_STATE, "The resource is not in a state that allows this action."
)
INVALID_REQUEST = ErrorKind(
    400, ErrorCode.INVALID_REQUEST, "The request does not fit this resource."
)
CLAIM_EXISTS = ErrorKind(409, ErrorCode.CLAIM_EXISTS, "You have already claimed this item.")
CONFLICT = ErrorKind(409, ErrorCode.CONFLICT, "The resource already exists.")
VALIDATION_FAILED = ErrorKind(422, ErrorCode.VALIDATION_FAILED, "The request is not valid.")
METHOD_NOT_ALLOWED = ErrorKind(405, ErrorCode.METHOD_NOT_ALLOWED, "Method not allowed.")
PAYLOAD_TOO_LARGE = ErrorKind(413, ErrorCode.PAYLOAD_TOO_LARGE, "The request body is too large.")
ORIGIN_REJECTED = ErrorKind(403, ErrorCode.ORIGIN_REJECTED, "Request origin not allowed.")
CLIENT_HEADER_REQUIRED = ErrorKind(
    403, ErrorCode.CLIENT_HEADER_REQUIRED, "This request must come from the FindBack app."
)
TEMPORARILY_UNAVAILABLE = ErrorKind(
    503, ErrorCode.TEMPORARILY_UNAVAILABLE, "Temporarily unavailable. Please retry."
)
INTERNAL_ERROR = ErrorKind(500, ErrorCode.INTERNAL_ERROR, "Something went wrong.")
# P6-8: no Google OAuth client in this environment (dev). Not transient: no Retry-After.
OAUTH_UNAVAILABLE = ErrorKind(
    503, ErrorCode.OAUTH_UNAVAILABLE, "Google sign-in is not available here."
)
IDEMPOTENCY_KEY_REQUIRED = ErrorKind(
    400, ErrorCode.IDEMPOTENCY_KEY_REQUIRED, "A valid Idempotency-Key header is required."
)
IDEMPOTENCY_KEY_REUSED = ErrorKind(
    422,
    ErrorCode.IDEMPOTENCY_KEY_REUSED,
    "This Idempotency-Key was already used for a different request.",
)
# Photo pipeline (architecture section 8.4): every refusal is a 422.
THUMBNAIL_NOT_APPROVED = ErrorKind(
    422, ErrorCode.THUMBNAIL_NOT_APPROVED, "The thumbnail has not been approved."
)
THUMBNAIL_TOO_LARGE = ErrorKind(
    422, ErrorCode.THUMBNAIL_TOO_LARGE, "The photo could not be made small enough."
)
ID_OR_CARD_BLOCKED = ErrorKind(
    422, ErrorCode.ID_OR_CARD_BLOCKED, "Photos of IDs or bank cards cannot be posted."
)
INVALID_IMAGE = ErrorKind(
    422, ErrorCode.INVALID_IMAGE, "The file is not a supported JPEG, PNG or WebP image."
)
PHOTO_CHECK_INVALID = ErrorKind(
    422, ErrorCode.PHOTO_CHECK_INVALID, "The photo must be checked again."
)
# AI endpoints (Phase 8).
CONSENT_REQUIRED = ErrorKind(
    409, ErrorCode.CONSENT_REQUIRED, "Searching in this language needs your consent to cloud help."
)
MATCHING_UNAVAILABLE = ErrorKind(
    503, ErrorCode.MATCHING_UNAVAILABLE, "Matching is not available right now."
)
RATE_LIMITED = ErrorKind(
    429, ErrorCode.RATE_LIMITED, "Too many requests. Please wait a moment and try again."
)

# A policy refusal, by reason (P5-2: INVALID_STATE -> 409, INVALID_REQUEST -> 400).
BY_REASON: dict[DenyReason, ErrorKind] = {
    DenyReason.UNAUTHENTICATED: UNAUTHENTICATED,
    DenyReason.NOT_FOUND: NOT_FOUND,
    DenyReason.FORBIDDEN: FORBIDDEN,
    DenyReason.INVALID_STATE: INVALID_STATE,
    DenyReason.INVALID_REQUEST: INVALID_REQUEST,
    DenyReason.CLAIM_EXISTS: CLAIM_EXISTS,
}

# Service errors that carry a code the architecture names take that code's kind.
BY_CODE: dict[ErrorCode, ErrorKind] = {
    ErrorCode.CLAIM_EXISTS: CLAIM_EXISTS,
    ErrorCode.IDEMPOTENCY_KEY_REQUIRED: IDEMPOTENCY_KEY_REQUIRED,
    ErrorCode.IDEMPOTENCY_KEY_REUSED: IDEMPOTENCY_KEY_REUSED,
    ErrorCode.THUMBNAIL_NOT_APPROVED: THUMBNAIL_NOT_APPROVED,
    ErrorCode.THUMBNAIL_TOO_LARGE: THUMBNAIL_TOO_LARGE,
    ErrorCode.ID_OR_CARD_BLOCKED: ID_OR_CARD_BLOCKED,
    ErrorCode.INVALID_IMAGE: INVALID_IMAGE,
    ErrorCode.PHOTO_CHECK_INVALID: PHOTO_CHECK_INVALID,
    ErrorCode.VALIDATION_FAILED: VALIDATION_FAILED,
    ErrorCode.CONSENT_REQUIRED: CONSENT_REQUIRED,
    ErrorCode.MATCHING_UNAVAILABLE: MATCHING_UNAVAILABLE,
    ErrorCode.TEMPORARILY_UNAVAILABLE: TEMPORARILY_UNAVAILABLE,
}

# Framework HTTP errors (unknown route, wrong method, body too large, ...).
BY_STATUS: dict[int, ErrorKind] = {
    400: INVALID_REQUEST,
    401: UNAUTHENTICATED,
    403: FORBIDDEN,
    404: NOT_FOUND,
    405: METHOD_NOT_ALLOWED,
    409: CONFLICT,
    413: PAYLOAD_TOO_LARGE,
    422: VALIDATION_FAILED,
    429: RATE_LIMITED,
    503: TEMPORARILY_UNAVAILABLE,
}

# Errors the Firestore SDK itself retries as transient. A ``RetryError`` (retries
# exhausted) whose last error is one of these means Firestore is unavailable: 503.
# Any other ``RetryError`` stays a 500 (audit minor 4).
TRANSIENT_FIRESTORE_ERRORS: tuple[type[Exception], ...] = (
    Aborted,
    DeadlineExceeded,
    InternalServerError,
    ResourceExhausted,
    ServiceUnavailable,
)

# Headers a framework error may pass on; anything else it sets is dropped.
FORWARDED_HEADERS = frozenset({"allow", "retry-after"})


class ApiError(Exception):
    """Raised by the API layer itself (for example a missing sign-in)."""

    def __init__(self, kind: ErrorKind, headers: dict[str, str] | None = None) -> None:
        super().__init__(kind.code.value)
        self.kind = kind
        self.headers = headers or {}


def kind_for_service_error(error: ServiceError) -> ErrorKind:
    if error.code is not None and error.code in BY_CODE:
        return BY_CODE[error.code]
    return BY_REASON[error.reason]


def kind_for_status(status: int) -> ErrorKind:
    if status in BY_STATUS:
        return BY_STATUS[status]
    return INTERNAL_ERROR if status >= 500 else INVALID_REQUEST


def request_id_of(request: Request) -> str:
    value = getattr(request.state, REQUEST_ID_STATE, "")
    return value if isinstance(value, str) else ""


def error_body(kind: ErrorKind, request_id: str) -> dict[str, str]:
    body = ErrorResponse(code=kind.code, message=kind.message, request_id=request_id)
    return body.model_dump(mode="json")


def error_response(
    kind: ErrorKind, request_id: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    return JSONResponse(error_body(kind, request_id), status_code=kind.status, headers=headers)


def _unavailable(request: Request) -> JSONResponse:
    return error_response(
        TEMPORARILY_UNAVAILABLE, request_id_of(request), {"Retry-After": RETRY_AFTER_SECONDS}
    )


async def _api_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)  # noqa: S101 (registered for this type only)
    return error_response(exc.kind, request_id_of(request), exc.headers)


async def _service_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ServiceError)  # noqa: S101 (registered for this type only)
    request_id = request_id_of(request)
    kind = kind_for_service_error(exc)
    logger.info("request %s refused: %s (%s)", request_id, exc.rule, kind.code.value)
    return error_response(kind, request_id)


async def _contention(request: Request, exc: Exception) -> JSONResponse:
    logger.warning("request %s unavailable: %s", request_id_of(request), type(exc).__name__)
    return _unavailable(request)


async def _auth_unavailable(request: Request, exc: Exception) -> JSONResponse:
    # Firebase Auth could not answer: the caller may well be signed in (P6-9), so 503.
    logger.warning("request %s unavailable: auth (%s)", request_id_of(request), exc)
    return _unavailable(request)


async def _retry_exhausted(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RetryError)  # noqa: S101 (registered for this type only)
    request_id = request_id_of(request)
    cause = type(exc.cause).__name__
    if isinstance(exc.cause, TRANSIENT_FIRESTORE_ERRORS):
        logger.warning("request %s unavailable: retries exhausted (%s)", request_id, cause)
        return _unavailable(request)
    logger.error("request %s failed: retries exhausted (%s)", request_id, cause)
    return error_response(INTERNAL_ERROR, request_id)


async def _document_exists(request: Request, exc: Exception) -> JSONResponse:
    del exc
    return error_response(CONFLICT, request_id_of(request))


async def _validation(request: Request, exc: Exception) -> JSONResponse:
    # The details (which hold the input) are never sent back; only their kinds are logged.
    assert isinstance(exc, RequestValidationError)  # noqa: S101 (registered for this type only)
    kinds = sorted({str(error.get("type", "")) for error in exc.errors()})
    logger.info("request %s failed validation: %s", request_id_of(request), kinds)
    return error_response(VALIDATION_FAILED, request_id_of(request))


async def _http_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101 (registered for this type only)
    headers = {
        name: value
        for name, value in (exc.headers or {}).items()
        if name.lower() in FORWARDED_HEADERS
    }
    return error_response(kind_for_status(exc.status_code), request_id_of(request), headers)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(ServiceError, _service_error)
    app.add_exception_handler(TransactionContentionError, _contention)
    app.add_exception_handler(DeadlineExceeded, _contention)
    app.add_exception_handler(ServiceUnavailable, _contention)
    app.add_exception_handler(AuthUnavailableError, _auth_unavailable)
    app.add_exception_handler(RetryError, _retry_exhausted)
    app.add_exception_handler(DocumentExistsError, _document_exists)
    app.add_exception_handler(RequestValidationError, _validation)
    app.add_exception_handler(StarletteHTTPException, _http_error)
