"""HTTP middleware: request ID, security headers, 500 fallback, Origin/CSRF, body limits.

All three are plain ASGI middleware, so their refusals use the API error format
and never depend on how a route reads its body. Order, outermost first:

1. ``RequestContextMiddleware``: gives every request a server-made ID, adds the
   security headers (P5-8) to every response, and turns any unhandled exception
   into ``500 internal_error`` (details are logged, never sent). Browser hardening:
   ``X-Frame-Options: DENY`` always; a restrictive ``Content-Security-Policy`` unless
   the route set its own (the dev login page) or the path is exempt (the dev API
   docs page); ``Strict-Transport-Security`` only when the public URL is HTTPS.
2. ``OriginGuardMiddleware``: architecture section 5.3 for state-changing methods.
3. ``BodyLimitMiddleware``: request body size limits (P5-7).
"""

import logging
import re
import uuid
from collections.abc import Iterable, Mapping, MutableMapping
from typing import Any
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from findback_backend.api.errors import (
    CLIENT_HEADER_REQUIRED,
    INTERNAL_ERROR,
    INVALID_REQUEST,
    ORIGIN_REJECTED,
    PAYLOAD_TOO_LARGE,
    REQUEST_ID_STATE,
    ErrorKind,
    error_response,
)
from findback_contracts.limits import PHOTO_MAX_BYTES

logger = logging.getLogger("findback.api")

REQUEST_ID_HEADER = "X-Request-ID"
CLIENT_HEADER = "X-FindBack-Client"
CLIENT_HEADER_VALUE = "streamlit"
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("Cache-Control", "no-store"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Frame-Options", "DENY"),
)
# The API answers JSON and redirects: nothing it sends needs scripts, styles or frames.
DEFAULT_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
HSTS_VALUE = "max-age=31536000"
_CSP = b"content-security-policy"

DEFAULT_BODY_LIMIT = 64 * 1024
ITEM_BODY_LIMIT = 448 * 1024  # an item may carry a thumbnail of up to 350,000 characters
# An approved thumbnail (as above) and its token (decision 9 of Phase 8).
DESCRIBE_BODY_LIMIT = 512 * 1024
# A photo upload: the file (checked against PHOTO_MAX_BYTES by the route) plus the
# multipart framing, the check token and the regions.
PHOTO_BODY_LIMIT = PHOTO_MAX_BYTES + 64 * 1024


def _state(scope: Scope) -> MutableMapping[str, Any]:
    state: MutableMapping[str, Any] = scope.setdefault("state", {})
    return state


def _request_id(scope: Scope) -> str:
    value = _state(scope).get(REQUEST_ID_STATE, "")
    return value if isinstance(value, str) else ""


async def _send_error(
    scope: Scope,
    receive: Receive,
    send: Send,
    kind: ErrorKind,
    headers: dict[str, str] | None = None,
) -> None:
    await error_response(kind, _request_id(scope), headers)(scope, receive, send)


class RequestContextMiddleware:
    def __init__(
        self, app: ASGIApp, *, hsts: bool = False, csp_exempt_paths: Iterable[str] = ()
    ) -> None:
        self.app = app
        self._hsts = hsts
        self._csp_exempt = frozenset(csp_exempt_paths)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid.uuid4().hex  # made here; a client-sent ID is never trusted
        _state(scope)[REQUEST_ID_STATE] = request_id
        started = False
        csp = scope.get("path", "") not in self._csp_exempt

        async def send_with_headers(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() not in _OVERRIDDEN
                ]
                headers.extend(_EXTRA_HEADERS)
                if csp and not any(name.lower() == _CSP for name, _ in headers):
                    headers.append((_CSP, DEFAULT_CSP.encode()))
                if self._hsts:
                    headers.append((b"strict-transport-security", HSTS_VALUE.encode()))
                headers.append((REQUEST_ID_HEADER.lower().encode(), request_id.encode()))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception:
            logger.exception("request %s failed", request_id)
            if started:
                raise
            await error_response(INTERNAL_ERROR, request_id)(scope, receive, send_with_headers)


_EXTRA_HEADERS: list[tuple[bytes, bytes]] = [
    (name.lower().encode(), value.encode()) for name, value in SECURITY_HEADERS
]
_OVERRIDDEN = frozenset(name for name, _ in _EXTRA_HEADERS) | {
    REQUEST_ID_HEADER.lower().encode(),
    b"strict-transport-security",
}


def origin_of(value: str) -> str | None:
    """``scheme://host[:port]`` of an Origin or Referer value, or None if it has none."""
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return None
    default_port = {"http": 80, "https": 443}[parts.scheme]
    host = parts.hostname
    if ":" in host:
        host = f"[{host}]"
    shown_port = "" if port is None or port == default_port else f":{port}"
    return f"{parts.scheme}://{host}{shown_port}"


def _origins(values: Iterable[str]) -> frozenset[str]:
    return frozenset(origin for value in values if (origin := origin_of(value)) is not None)


class OriginGuardMiddleware:
    """Architecture section 5.3, for POST/PUT/PATCH/DELETE.

    * ``Origin`` or ``Referer``, when present, must be on the allowlist
      (``403 origin_rejected``). ``Origin: null`` is refused.
    * A request that carries ``Authorization`` must also carry
      ``X-FindBack-Client: streamlit`` (``403 client_header_required``). A request
      without ``Authorization`` passes on and is refused with 401 by the route.
    * Cookies are never read (data endpoints authenticate from ``Authorization`` only).

    ``extra_origins`` adds origins for one exact path only. ``create_app`` uses it in
    dev/test for the dev login form, which posts from the backend's own origin (P6-7);
    prod passes none.

    ``guarded_paths`` are exact paths checked the same way for **every** method, GETs
    included: ``GET /auth/logout/complete`` is a browser navigation whose ``Origin`` and
    ``Referer`` must be on the allowlist when present (section 5.3, decision D8-3).
    """

    def __init__(
        self,
        app: ASGIApp,
        allowed_origins: Iterable[str],
        extra_origins: Mapping[str, Iterable[str]] | None = None,
        guarded_paths: Iterable[str] = (),
    ) -> None:
        self.app = app
        self.guarded = frozenset(guarded_paths)
        self.allowed = _origins(allowed_origins)
        self.extra = {
            path: self.allowed | _origins(values) for path, values in (extra_origins or {}).items()
        }

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and (
            scope["method"] in UNSAFE_METHODS or scope["path"] in self.guarded
        ):
            allowed = self.extra.get(scope["path"], self.allowed)
            kind = self._refusal(Headers(scope=scope), allowed)
            if kind is not None:
                await _send_error(scope, receive, send, kind)
                return
        await self.app(scope, receive, send)

    def _refusal(self, headers: Headers, allowed: frozenset[str]) -> ErrorKind | None:
        for name in ("origin", "referer"):
            for value in headers.getlist(name):
                if origin_of(value) not in allowed:
                    return ORIGIN_REJECTED
        if "authorization" in headers and headers.get(CLIENT_HEADER) != CLIENT_HEADER_VALUE:
            return CLIENT_HEADER_REQUIRED
        return None


class BodyTooLargeError(HTTPException):
    """Raised while a route reads a streamed body that grows past its limit."""

    def __init__(self) -> None:
        super().__init__(413)


class BodyLimitMiddleware:
    """Refuse bodies over the limit with ``413 payload_too_large`` (decision P5-7).

    ``Content-Length`` is checked before anything is read; a body without one
    (chunked) is counted while the route reads it.
    """

    def __init__(self, app: ASGIApp, api_prefix: str) -> None:
        self.app = app
        self._item_create = f"{api_prefix}/items"
        self._item_replace = re.compile(rf"{re.escape(api_prefix)}/items/[^/]+")
        self._photo_describe = f"{api_prefix}/photos/describe"
        self._photo_uploads = {f"{api_prefix}/photos/check", f"{api_prefix}/photos/redact"}

    def limit_for(self, method: str, path: str) -> int:
        if (method == "POST" and path == self._item_create) or (
            method == "PUT" and self._item_replace.fullmatch(path)
        ):
            return ITEM_BODY_LIMIT
        if method == "POST" and path in self._photo_uploads:
            return PHOTO_BODY_LIMIT
        if method == "POST" and path == self._photo_describe:
            return DESCRIBE_BODY_LIMIT
        return DEFAULT_BODY_LIMIT

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self.limit_for(scope["method"], scope["path"])
        declared = Headers(scope=scope).get("content-length")
        if declared is not None:
            # ASCII only: "\u00b2".isdigit() is true but int() refuses it (audit minor 1).
            if not (declared.isascii() and declared.isdigit()):
                await _send_error(scope, receive, send, INVALID_REQUEST)
                return
            if int(declared) > limit:
                await _send_error(scope, receive, send, PAYLOAD_TOO_LARGE)
                return
        received = 0

        async def counted_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise BodyTooLargeError
            return message

        await self.app(scope, counted_receive, send)
