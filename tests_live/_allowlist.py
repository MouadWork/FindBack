"""The only network access the live suite has, enforced at two levels.

1. HTTP: each transport refuses any request that is not one of ``ENDPOINTS``.
2. Sockets: only the allowed hosts resolve, and only to the addresses they resolved
   to can a connection be opened, so a library with its own client is blocked too.

None of these endpoints can reach Firestore or administer Firebase Auth. The checks that
need more (L1-L5, L8, L9) declare it through ``_guard.Scope``; this list stays as it is.
"""

import socket
import threading
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpx
import requests
from requests.adapters import HTTPAdapter

ENDPOINTS = frozenset(
    {
        ("POST", "oauth2.googleapis.com", "/token"),
        ("GET", "www.googleapis.com", "/oauth2/v1/certs"),
        ("POST", "identitytoolkit.googleapis.com", "/v1/accounts:signInWithIdp"),
    }
)
HOSTS = frozenset(host for _, host, _ in ENDPOINTS)


class BlockedError(RuntimeError):
    """Outside the allowlist. Not an HTTP or OS error, so no client mistakes it for an outage."""


def check_request(method: str, url: str) -> None:
    parts = urlsplit(url)
    allowed = (method.upper(), parts.netloc, parts.path) in ENDPOINTS
    if parts.scheme != "https" or parts.query or not allowed:
        raise BlockedError(f"request outside the live allowlist: {method} {parts.hostname}")


class AllowlistTransport(httpx.BaseTransport):
    """httpx transport for the app's clients; remembers the last answer."""

    def __init__(self, inner: httpx.BaseTransport | None = None) -> None:
        self._inner = inner or httpx.HTTPTransport(trust_env=False)
        self.status: int | None = None
        self.body = b""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        check_request(request.method, str(request.url))
        answer = self._inner.handle_request(request)
        self.body = answer.read()  # already decompressed, so no encoding header is kept
        self.status = answer.status_code
        answer.close()
        return self._copy()

    def close(self) -> None:
        self._inner.close()  # otherwise the real connection's socket is left open

    def _copy(self) -> httpx.Response:
        assert self.status is not None  # noqa: S101 (test helper)
        headers = {"content-type": "application/json"}
        return httpx.Response(self.status, headers=headers, content=self.body)

    def replay(self) -> httpx.MockTransport:
        """The last answer again, without any network access."""
        return httpx.MockTransport(lambda _request: self._copy())


class AllowlistAdapter(HTTPAdapter):
    """The same rule for google-auth, which uses requests."""

    def send(self, request: requests.PreparedRequest, *args: Any, **kwargs: Any) -> Any:
        check_request(request.method or "", request.url or "")
        return super().send(request, *args, **kwargs)


def allowlisted_session() -> requests.Session:
    session = requests.Session()
    session.trust_env = False  # no proxy or .netrc
    session.max_redirects = 0
    session.adapters.clear()
    session.mount("https://", AllowlistAdapter())
    session.mount("http://", AllowlistAdapter())
    return session


LOOPBACK = frozenset({"127.0.0.1", "::1"})


class SocketGuard:
    """Process-wide; installed only after the gate (conftest and the cleanup command)."""

    def __init__(self) -> None:
        self._addresses: set[str] = set()
        self._undo: list[tuple[object, str, Any]] = []
        self._pairing = threading.local()

    def resolving(self, original: Callable[..., Any]) -> Callable[..., Any]:
        def getaddrinfo(host: object, *args: Any, **kwargs: Any) -> Any:
            name = host.decode("ascii", "replace") if isinstance(host, bytes) else host
            if name not in HOSTS:
                raise BlockedError(f"host outside the live allowlist: {name!r}")
            found = original(host, *args, **kwargs)
            self._addresses.update(entry[4][0] for entry in found)
            return found

        return getaddrinfo

    def connecting(self, original: Callable[..., Any]) -> Callable[..., Any]:
        def connect(sock: Any, address: Any) -> Any:
            allowed = isinstance(address, tuple) and (
                address[0] in self._addresses
                or (address[0] in LOOPBACK and getattr(self._pairing, "active", False))
            )
            if not allowed:
                raise BlockedError("connection outside the live allowlist")
            return original(sock, address)

        return connect

    def pairing(self, original: Callable[..., Any]) -> Callable[..., Any]:
        """Windows has no native socket pair: Python connects two loopback sockets, and
        every asyncio event loop needs one. Only that call, in its own thread, may."""

        def socketpair(*args: Any, **kwargs: Any) -> Any:
            self._pairing.active = True
            try:
                return original(*args, **kwargs)
            finally:
                self._pairing.active = False

        return socketpair

    def install(self) -> None:
        if self._undo:
            return
        self._replace(socket, "getaddrinfo", self.resolving(socket.getaddrinfo))
        for name in ("gethostbyname", "gethostbyname_ex"):
            self._replace(socket, name, _refuse_lookup)
        self._replace(socket, "socketpair", self.pairing(socket.socketpair))
        for name in ("connect", "connect_ex"):
            self._replace(socket.socket, name, self.connecting(getattr(socket.socket, name)))

    def _replace(self, owner: object, name: str, replacement: Callable[..., Any]) -> None:
        self._undo.append((owner, name, getattr(owner, name)))
        setattr(owner, name, replacement)

    def uninstall(self) -> None:
        while self._undo:
            owner, name, original = self._undo.pop()
            setattr(owner, name, original)
        self._addresses.clear()


def _refuse_lookup(host: object) -> Any:
    raise BlockedError(f"lookup outside the live allowlist: {host!r}")
