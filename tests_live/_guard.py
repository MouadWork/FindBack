"""What one live check may send, and the guards that enforce it for the whole process.

A ``Scope`` is a closed list of calls with a maximum for each, plus the only users and
documents they may name. Without an active scope, only the three L6/L7 endpoints of
``_allowlist`` work and Firestore is unreachable.

``LiveGuards`` enforces this below every client library: ``requests`` (firebase-admin
and google-auth), ``httpx`` and gRPC (Firestore, see ``_firestore_guard``). firebase-admin
repeats a failed request by itself inside one permitted call, so the limits count
calls, not packets. A scope with ``retries=False`` (L1 to L5, L8,
L9 and every cleanup) switches every such repeat off.
"""

import base64
import json
import os
import threading
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from enum import StrEnum
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import requests
from requests.adapters import HTTPAdapter
from tests_live._allowlist import BlockedError, SocketGuard, check_request
from tests_live._gate import KEY_FILE, VERIFICATION_PROJECT
from urllib3.util import Retry

SESSION_SECONDS = 300  # the shortest session cookie Firebase makes


class RetryRefusedError(BlockedError):
    """Something was about to be sent after a failure, in a scope without retries."""


class Call(StrEnum):
    TOKEN = "service-account token"  # noqa: S105 (a label)
    SIGN_IN = "custom-token sign-in"
    ID_CERTS = "ID-token certificates"
    COOKIE_CERTS = "session-cookie certificates"
    LOOKUP = "user lookup"
    CREATE_COOKIE = "create session cookie"
    UPDATE = "revoke or disable a user"
    DELETE = "delete a user"
    CREATE_DOCUMENT = "create a document"
    DELETE_DOCUMENT = "delete a document"
    READ_DOCUMENT = "read a document"
    READY_PROBE = "readiness query"


IDENTITY = "identitytoolkit.googleapis.com"
CERTS = "www.googleapis.com"
ACCOUNTS = f"/v1/projects/{VERIFICATION_PROJECT}"
ID_CERTS_PATH = "/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"
COOKIE_CERTS_PATH = "/identitytoolkit/v3/relyingparty/publicKeys"
HTTP_CALLS: dict[tuple[str, str, str], Call] = {
    ("POST", "oauth2.googleapis.com", "/token"): Call.TOKEN,
    ("POST", IDENTITY, "/v1/accounts:signInWithCustomToken"): Call.SIGN_IN,
    ("GET", CERTS, ID_CERTS_PATH): Call.ID_CERTS,
    ("GET", CERTS, COOKIE_CERTS_PATH): Call.COOKIE_CERTS,
    ("POST", IDENTITY, f"{ACCOUNTS}/accounts:lookup"): Call.LOOKUP,
    ("POST", IDENTITY, f"{ACCOUNTS}:createSessionCookie"): Call.CREATE_COOKIE,
    ("POST", IDENTITY, f"{ACCOUNTS}/accounts:update"): Call.UPDATE,
    ("POST", IDENTITY, f"{ACCOUNTS}/accounts:delete"): Call.DELETE,
}
JWT_GRANT = "urn:ietf:params:oauth:grant-type:jwt-bearer"


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({name for name, _ in pairs}) != len(pairs):
        raise ValueError("repeated name")
    return dict(pairs)


def _json_body(body: bytes) -> dict[str, Any]:
    try:
        data = json.loads(body, object_pairs_hook=_unique)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise BlockedError("request body is not one JSON object")
    return data


def _claims(token: object) -> dict[str, Any]:
    """The unverified claims: only used to refuse a token that names someone else."""
    try:
        part = str(token).split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (IndexError, ValueError):
        claims = None
    if not isinstance(claims, dict):
        raise BlockedError("request body holds no readable token")
    return claims


class Scope:
    """``limits``: how many times each call may be made; a call not listed is refused.

    ``users`` and ``documents`` return the allowed IDs at the time of the call. For a
    run they come from its ledger, so nothing can be created before it is recorded.

    ``retries=False``: each permitted call is sent once. The libraries' own retries are
    switched off, and after one failed HTTP call nothing else is sent at all, which also
    stops google-auth's loop for tokens and its second try after a 401.
    """

    def __init__(
        self,
        limits: Mapping[Call, int],
        *,
        users: Callable[[], Collection[str]] = tuple,
        documents: Callable[[], Collection[str]] = tuple,
        uid_prefix: str = "",
        retries: bool = True,
    ) -> None:
        self.retries = retries
        self._failed = False
        self.used: Counter[Call] = Counter()
        self._limits = dict(limits)
        self._users = users
        self._documents = documents
        self._uid_prefix = uid_prefix
        self._lock = threading.Lock()

    def spend(self, call: Call) -> None:
        with self._lock:
            if self._failed:
                raise RetryRefusedError(f"not sent after an earlier failure: {call}")
            if self.used[call] >= self._limits.get(call, 0):
                raise BlockedError(f"not allowed here, or over its limit: {call}")
            self.used[call] += 1

    def send_once[R: (requests.Response, httpx.Response)](self, send: Callable[[], R]) -> R:
        self._failed = True  # unless an answer proves otherwise
        response = send()
        self._failed = response.status_code != 200
        return response

    def next_record(self) -> None:
        """Cleanup only: a failure ends the work on one record, not on the others."""
        self._failed = False

    def check_user(self, uid: object) -> None:
        if not isinstance(uid, str) or uid not in self._users():
            raise BlockedError("the request names a user outside this run")

    def check_document(self, document_id: str) -> None:
        if document_id not in self._documents():
            raise BlockedError("the request names a document outside this run")

    def check_owner(self, uid: object) -> None:
        """The ``uid`` stored in a document; it needn't be a real user."""
        if not isinstance(uid, str) or not self._uid_prefix or not uid.startswith(self._uid_prefix):
            raise BlockedError("the document would belong to a user outside this run")

    def check_http(self, method: str, url: str, body: bytes) -> None:
        parts = urlsplit(url)
        call = HTTP_CALLS.get((method.upper(), parts.netloc, parts.path))
        if call is None or parts.scheme != "https" or parts.query:
            raise BlockedError(f"request outside the live allowlist: {method} {parts.hostname}")
        if not self._valid_body(call, body):
            raise BlockedError(f"unexpected request body: {call}")
        self.spend(call)

    def _valid_body(self, call: Call, body: bytes) -> bool:
        if call in {Call.ID_CERTS, Call.COOKIE_CERTS}:
            return not body
        if call is Call.TOKEN:
            form = parse_qs(body.decode("ascii", "replace"))
            return set(form) == {"assertion", "grant_type"} and form["grant_type"] == [JWT_GRANT]
        data = _json_body(body)
        match call:
            case Call.SIGN_IN:
                self.check_user(_claims(data.get("token")).get("uid"))
                return set(data) == {"token", "returnSecureToken"}
            case Call.CREATE_COOKIE:
                claims = _claims(data.get("idToken"))
                self.check_user(claims.get("sub"))
                return (
                    set(data) == {"idToken", "validDuration"}
                    and claims.get("aud") == VERIFICATION_PROJECT
                    and data["validDuration"] == SESSION_SECONDS
                )
            case Call.LOOKUP:
                ids = data.get("localId")
                if not isinstance(ids, list) or len(ids) != 1:
                    return False
                self.check_user(ids[0])
                return set(data) == {"localId"}
            case Call.UPDATE:
                self.check_user(data.get("localId"))
                change = {name: value for name, value in data.items() if name != "localId"}
                disables = set(change) == {"disableUser"} and change["disableUser"] is True
                revokes = set(change) == {"validSince"} and type(change["validSince"]) is int
                return disables or revokes
            case Call.DELETE:
                self.check_user(data.get("localId"))
                return set(data) == {"localId"}
        return False


def _body_of(request: requests.PreparedRequest) -> bytes:
    body = request.body
    if body is None:
        return b""
    if isinstance(body, str):
        return body.encode("utf-8")
    if isinstance(body, bytes):
        return body
    raise BlockedError("streamed request body")


class LiveGuards:
    """Installed once, after the gate and before any client exists."""

    def __init__(self) -> None:
        self.scope: Scope | None = None
        self._sockets = SocketGuard()
        self._undo: list[Callable[[], None]] = []

    @contextmanager
    def allow(self, scope: Scope) -> Iterator[Scope]:
        if not self._undo:
            raise BlockedError("the guards are not installed")
        if self.scope is not None:
            raise BlockedError("another scope is active")
        self.scope = scope
        try:
            yield scope
        finally:
            self.scope = None

    def check_http(self, method: str, url: str, body: bytes) -> None:
        if self.scope is None:
            check_request(method, url)  # L6 and L7
        else:
            self.scope.check_http(method, url, body)

    def install(self) -> None:
        if self._undo:
            return
        # Imported here: the Firestore rules use Call and Scope from this module.
        from tests_live._firestore_guard import install_grpc_guard

        requests_send = HTTPAdapter.send
        httpx_send = httpx.HTTPTransport.handle_request

        def send(
            adapter: HTTPAdapter, request: requests.PreparedRequest, *args: Any, **kwargs: Any
        ) -> requests.Response:
            self.check_http(request.method or "", request.url or "", _body_of(request))
            scope = self.scope
            if scope is None or scope.retries:
                return requests_send(adapter, request, *args, **kwargs)
            configured = adapter.max_retries
            adapter.max_retries = Retry(0, read=False)  # requests' own "no retries"
            try:
                return scope.send_once(lambda: requests_send(adapter, request, *args, **kwargs))
            finally:
                adapter.max_retries = configured

        def handle_request(
            transport: httpx.HTTPTransport, request: httpx.Request
        ) -> httpx.Response:
            self.check_http(request.method, str(request.url), request.read())
            scope = self.scope
            if scope is None or scope.retries:
                return httpx_send(transport, request)
            # httpx never repeats a request, and only reconnects if a transport asks for it.
            return scope.send_once(lambda: httpx_send(transport, request))

        async def refuse_async(*_args: object) -> httpx.Response:
            raise BlockedError("asynchronous HTTP is not used by the live suite")

        self._sockets.install()
        self._undo.append(self._sockets.uninstall)
        self._replace(HTTPAdapter, "send", send)
        self._replace(httpx.HTTPTransport, "handle_request", handle_request)
        self._replace(httpx.AsyncHTTPTransport, "handle_async_request", refuse_async)
        install_grpc_guard(self._replace, lambda: self.scope)

    def use_key_file(self, key_file: Path) -> None:
        """Application Default Credentials for this process, until ``uninstall``."""
        if not self._undo:
            raise BlockedError("the guards are not installed")
        before = os.environ.get(KEY_FILE)

        def restore() -> None:
            if before is None:
                os.environ.pop(KEY_FILE, None)
            else:
                os.environ[KEY_FILE] = before

        self._undo.append(restore)
        os.environ[KEY_FILE] = str(key_file)

    def uninstall(self) -> None:
        while self._undo:
            self._undo.pop()()

    def _replace(self, owner: Any, name: str, replacement: object) -> None:
        original = getattr(owner, name)
        self._undo.append(lambda: setattr(owner, name, original))
        setattr(owner, name, replacement)
