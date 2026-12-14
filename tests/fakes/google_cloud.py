"""A local stand-in for the Google endpoints the live suite uses (Phase 6B-1 rehearsal).

HTTP answers come straight from memory; Firestore is a small gRPC server on loopback.
Tokens are really signed (RS256, made-up keys), so the app's own verification runs
unchanged. Users and documents are written to a JSON file after every change, so a
second process can continue after a simulated crash.

``faults`` breaks one thing at a time; see ``FAULTS`` and ``CALL_FAULTS``.
"""

import base64
import datetime as dt
import io
import json
import os
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import grpc  # type: ignore[import-untyped]
import httpx
import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from google.auth import crypt
from google.auth import jwt as google_jwt
from google.cloud.firestore_v1 import types
from requests.adapters import HTTPAdapter
from urllib3 import HTTPResponse

PROJECT = "findback-verification"
KEY_ID = "rehearsal-key"
FAULTS = frozenset(
    {
        "sign-in-answer-lost",  # the user is created, but the caller sees a timeout
        "crash-after-sign-in",  # the process dies right after the user is created
        "crash-after-commit",  # the same for a Firestore document
        "commit-answer-lost",
        "delete-user-fails",
        "delete-document-fails",
        "second-user-delete-fails",
        "two-winners",  # Firestore accepts every create
        "losers-aborted",  # contention is reported as ABORTED
        "revocation-ignored",  # these three answer 200 and change nothing
        "disabling-ignored",
        "first-deletion-ignored",
        "token-fails",  # HTTP 503
        "lookup-fails",  # HTTP 503
        "lookup-unauthorized",  # HTTP 401
        "query-fails",  # UNAVAILABLE
        # Firebase answers createSessionCookie, but not with the cookie we expect:
        "cookie-missing",
        "cookie-is-the-id-token",
        "cookie-lifetime",
        "cookie-issuer",
        "cookie-other-user",
        "cookie-signature",
        "cookie-from-the-future",
        "cookie-already-revoked",
        "certificates-not-cacheable",
        "certificates-revalidated",  # each use asks again and gets HTTP 304
        "firestore-tokens",  # not a fault: gRPC gets its access tokens as in real life
        "forgery-accepted",  # the token checks are switched off (live_rehearsal.py)
    }
)
# With a number added: what happens to the n-th call, counted from 1.
CALL_FAULTS = (
    "fail-call-",  # HTTP 503 or UNAVAILABLE, before any effect
    "refuse-call-",  # HTTP 401 or UNAUTHENTICATED, before any effect
    "abort-call-",  # Firestore only: ABORTED, before any effect
    "drop-call-",  # HTTP only: the connection fails, before any effect
    "lose-call-",  # carried out, but the caller sees a timeout
    "crash-call-",  # carried out, then the process dies
    "late-call-",  # a Firestore write is carried out after the caller gave up
    "too-late-call-",  # the same, but after cleanup has finished
    "foreign-call-",  # the document read by this call belongs to someone else
    "changed-call-",  # the document changes right after this call has read it
)

NOT_MODIFIED = " (not modified)"  # added to the recorded call


class NoConnectionError(Exception):
    """The request never reached the server."""


class AnswerLostError(Exception):
    """The request was carried out; its answer never arrives."""


LATE_SECONDS, TOO_LATE_SECONDS = 2.0, 12.0
# A retry policy like one a server could announce: shows whether gRPC may repeat a call.
RETRY_POLICY = json.dumps(
    {
        "methodConfig": [
            {
                "name": [{}],
                "retryPolicy": {
                    "maxAttempts": 3,
                    "initialBackoff": "0.01s",
                    "maxBackoff": "0.02s",
                    "backoffMultiplier": 1,
                    "retryableStatusCodes": ["UNAVAILABLE", "UNAUTHENTICATED", "ABORTED"],
                },
            }
        ]
    }
)


def make_key() -> tuple[str, str]:
    """A new RSA key and a self-signed certificate for it, both PEM."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "rehearsal")])
    now = dt.datetime.now(dt.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )
    return private.decode(), certificate.public_bytes(serialization.Encoding.PEM).decode()


def _unverified(token: str) -> dict[str, Any]:
    return dict(google_jwt.decode(token, verify=False))  # type: ignore[no-untyped-call]


class _Body(io.BytesIO):
    """Ends like a real HTTP body, so that the certificate cache sees it complete."""

    @property
    def fp(self) -> io.BytesIO | None:
        return None if self.closed or self.tell() >= len(self.getvalue()) else self


class FakeGoogle:
    def __init__(self, state_file: Path, faults: frozenset[str] = frozenset()) -> None:
        kinds = {f: f[: f.rfind("-") + 1] for f in faults - FAULTS}
        unknown = {
            f
            for f, kind in kinds.items()
            if kind not in CALL_FAULTS or not f.removeprefix(kind).isdigit()
        }
        if unknown:
            raise ValueError(f"unknown faults: {sorted(unknown)}")
        self._state_file = state_file
        self._faults = faults
        self._lock = threading.Lock()
        self._deletions = 0
        private, self._certificate = make_key()
        self._signer = crypt.RSASigner.from_string(private, KEY_ID)  # type: ignore[no-untyped-call]
        state: dict[str, Any] = {"users": {}, "documents": {}}
        if state_file.is_file():
            state = json.loads(state_file.read_text(encoding="ascii"))
        self.users: dict[str, dict[str, Any]] = state["users"]
        self.documents: dict[str, str] = state["documents"]  # name -> base64 Document
        self.calls: list[str] = []
        self.http_retries: list[int | bool | None] = []  # what each HTTP connection allowed
        self.channel_retries: list[int] = []  # the same for gRPC; 1 is gRPC's default
        self.created: list[str] = []  # every successful creation of a document
        self.overlaps = 0  # reads and deletions that arrived during a creation
        self.secure_port = 0
        self._creating = 0
        self._idle = threading.Condition(self._lock)

    def _save(self) -> None:
        state = {"users": self.users, "documents": self.documents}
        self._state_file.write_text(json.dumps(state), encoding="ascii")

    def _sign(self, claims: dict[str, Any]) -> str:
        token: bytes = google_jwt.encode(self._signer, claims)  # type: ignore[no-untyped-call]
        return token.decode("ascii")

    def _record(self, call: str) -> int:
        with self._lock:
            self.calls.append(call)
            return len(self.calls)

    # --- HTTP -----------------------------------------------------------------------

    def caching(self, status: int, *, revalidates: bool) -> tuple[int, dict[str, str]]:
        """The status and cache headers for an answer, as the caller will see them."""
        if "certificates-not-cacheable" in self._faults:
            return status, {"cache-control": "no-store"}
        if "certificates-revalidated" in self._faults:
            headers = {"cache-control": "public, max-age=0", "etag": '"rehearsal"'}
            if revalidates:
                self.calls[-1] += NOT_MODIFIED
                return 304, headers
            return status, headers
        return status, {"cache-control": "public, max-age=3600"}

    def answer(self, method: str, url: str, body: bytes) -> tuple[int, dict[str, Any]]:
        parts = urlsplit(url)
        path = parts.path
        number = self._record(f"{method} {parts.netloc}{path}")
        for kind, status in (("fail-call-", 503), ("refuse-call-", 401)):
            if f"{kind}{number}" in self._faults:
                return status, {"error": {"code": status, "message": "REHEARSED"}}
        if f"drop-call-{number}" in self._faults:
            raise NoConnectionError
        answer = self._carry_out(parts.netloc, path, body)
        if f"crash-call-{number}" in self._faults:
            os._exit(99)
        if f"lose-call-{number}" in self._faults:
            raise AnswerLostError
        return answer

    def _carry_out(self, host: str, path: str, body: bytes) -> tuple[int, dict[str, Any]]:
        if host == "oauth2.googleapis.com" and path == "/token":
            return self._token(body)
        if host == "www.googleapis.com":
            return 200, {KEY_ID: self._certificate}
        if host == "identitytoolkit.googleapis.com":
            return self._identity(path, json.loads(body))
        raise AssertionError("the rehearsal received a request it doesn't know")

    def _token(self, body: bytes) -> tuple[int, dict[str, Any]]:
        if "token-fails" in self._faults:
            return 503, {"error": "unavailable"}
        form = parse_qs(body.decode())
        if "assertion" not in form:
            return 400, {"error": "invalid_grant", "error_description": "Malformed auth code."}
        audience = _unverified(form["assertion"][0]).get("target_audience")
        if audience is None:
            answer = {"access_token": "rehearsal", "expires_in": 3600, "token_type": "Bearer"}
            return 200, answer
        now = int(time.time())
        claims = {"iss": "https://accounts.google.com", "aud": audience, "sub": "1234"}
        return 200, {"id_token": self._sign(claims | {"iat": now, "exp": now + 3600})}

    def _identity(self, path: str, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        now = int(time.time())
        admin = f"/v1/projects/{PROJECT}"
        if path == "/v1/accounts:signInWithIdp":
            return self._error("INVALID_IDP_RESPONSE : Failed to parse")
        if path == "/v1/accounts:signInWithCustomToken":
            uid = _unverified(data["token"])["uid"]
            with self._lock:
                self.users.setdefault(uid, {"validSince": now, "disabled": False})
                self._save()
            if "crash-after-sign-in" in self._faults:
                os._exit(99)
            if "sign-in-answer-lost" in self._faults:
                raise httpx.ReadTimeout("rehearsed")
            return 200, {"idToken": self._sign(self._id_claims(uid, now)), "expiresIn": "3600"}
        if path == f"{admin}:createSessionCookie":
            return 200, self._cookie_answer(data["idToken"], data["validDuration"], now)
        if path == f"{admin}/accounts:lookup":
            for fault, status in (("lookup-fails", 503), ("lookup-unauthorized", 401)):
                if fault in self._faults:
                    return status, {"error": {"code": status, "message": "REHEARSED"}}
            found = [
                {
                    "localId": uid,
                    **self.users[uid],
                    "validSince": str(self.users[uid]["validSince"]),
                }
                for uid in data["localId"]
                if uid in self.users
            ]
            return 200, {"kind": "lookup", **({"users": found} if found else {})}
        return self._change_user(path.removeprefix(admin), data)

    def _cookie_answer(self, id_token: str, duration: int, now: int) -> dict[str, Any]:
        claims = _unverified(id_token) | {
            "iss": f"https://session.firebase.google.com/{PROJECT}",
            "iat": now,
            "exp": now + duration,
        }
        if "cookie-missing" in self._faults:
            return {"kind": "cookie"}
        if "cookie-is-the-id-token" in self._faults:
            return {"sessionCookie": id_token}
        if "cookie-already-revoked" in self._faults:
            with self._lock:
                self.users[claims["sub"]]["validSince"] = now + 60
                self._save()
        wrong: dict[str, dict[str, Any]] = {
            "cookie-lifetime": {"exp": now + 2 * duration},
            "cookie-issuer": {"iss": f"https://securetoken.google.com/{PROJECT}"},
            "cookie-other-user": {"sub": "live6b-someone-else"},
            "cookie-from-the-future": {"iat": now + 60},
        }
        for fault, change in wrong.items():
            if fault in self._faults:
                claims |= change
        if "cookie-signature" in self._faults:
            forger = crypt.RSASigner.from_string(make_key()[0], KEY_ID)  # type: ignore[no-untyped-call]
            forged: bytes = google_jwt.encode(forger, claims)  # type: ignore[no-untyped-call]
            return {"sessionCookie": forged.decode("ascii")}
        return {"sessionCookie": self._sign(claims)}

    def _change_user(self, path: str, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        uid = data["localId"]
        with self._lock:
            if uid not in self.users:
                return self._error("USER_NOT_FOUND")
            if path == "/accounts:delete":
                self._deletions += 1
                if "delete-user-fails" in self._faults or (
                    "second-user-delete-fails" in self._faults and self._deletions == 2
                ):
                    return 500, {"error": {"code": 500, "message": "INTERNAL"}}
                if "first-deletion-ignored" not in self._faults or self._deletions > 1:
                    del self.users[uid]
            elif path == "/accounts:update":
                if "validSince" in data and "revocation-ignored" not in self._faults:
                    self.users[uid]["validSince"] = data["validSince"]
                if data.get("disableUser") and "disabling-ignored" not in self._faults:
                    self.users[uid]["disabled"] = True
            else:
                raise AssertionError("the rehearsal received a request it doesn't know")
            self._save()
        return 200, {"kind": "changed", "localId": uid}

    @staticmethod
    def _id_claims(uid: str, now: int) -> dict[str, Any]:
        return {
            "iss": f"https://securetoken.google.com/{PROJECT}",
            "aud": PROJECT,
            "sub": uid,
            "user_id": uid,
            "auth_time": now,
            "iat": now,
            "exp": now + 3600,
            "firebase": {"identities": {}, "sign_in_provider": "custom"},
        }

    @staticmethod
    def _error(message: str) -> tuple[int, dict[str, Any]]:
        return 400, {"error": {"code": 400, "message": message}}

    # --- Firestore ------------------------------------------------------------------

    def _arrived(self, call: str, context: Any) -> int:
        number = self._record(call)
        for kind, code in (
            ("fail-call-", grpc.StatusCode.UNAVAILABLE),
            ("refuse-call-", grpc.StatusCode.UNAUTHENTICATED),
            ("abort-call-", grpc.StatusCode.ABORTED),
        ):
            if f"{kind}{number}" in self._faults:
                context.abort(code, "rehearsed")
        return number

    def _answering(self, number: int, context: Any) -> None:
        if f"crash-call-{number}" in self._faults:
            os._exit(99)
        if f"lose-call-{number}" in self._faults:
            context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, "rehearsed")

    def wait_until_idle(self) -> None:
        """Until every write that arrived has been carried out, however late."""
        with self._idle:
            self._idle.wait_for(lambda: not self._creating)

    def commit(self, request: types.CommitRequest, context: Any) -> types.CommitResponse:
        creates = types.Write.pb(request.writes[0]).WhichOneof("operation") == "update"
        with self._lock:
            self._creating += creates
            self.overlaps += not creates and self._creating > 0
        try:
            number = self._arrived("Commit", context)
            for kind, seconds in (("late", LATE_SECONDS), ("too-late", TOO_LATE_SECONDS)):
                if f"{kind}-call-{number}" in self._faults:
                    time.sleep(seconds)
            try:
                response = self._commit(request, context)
            except Exception:  # a refusal, such as ALREADY_EXISTS, is an answer as well
                self._answering(number, context)
                raise
            self._answering(number, context)
            return response
        finally:
            with self._idle:
                self._creating -= creates
                self._idle.notify_all()

    def _commit(self, request: types.CommitRequest, context: Any) -> types.CommitResponse:
        write = types.Write.pb(request.writes[0])
        now = dt.datetime.now(dt.UTC)
        with self._lock:
            if write.WhichOneof("operation") == "delete":
                if "delete-document-fails" in self._faults:
                    context.abort(grpc.StatusCode.UNAVAILABLE, "rehearsed")
                stored = types.Document.deserialize(base64.b64decode(self.documents[write.delete]))
                if types.Document.pb(stored).update_time != write.current_document.update_time:
                    context.abort(grpc.StatusCode.FAILED_PRECONDITION, "changed")
                del self.documents[write.delete]
            else:
                name = write.update.name
                if name in self.documents and "two-winners" not in self._faults:
                    aborted = "losers-aborted" in self._faults
                    code = "ABORTED" if aborted else "ALREADY_EXISTS"
                    context.abort(getattr(grpc.StatusCode, code), "rehearsed")
                document = types.Document(request.writes[0].update)
                document.create_time = document.update_time = now
                raw = types.Document.serialize(document)
                self.documents[name] = base64.b64encode(raw).decode("ascii")
                self.created.append(name)
            self._save()
        if "crash-after-commit" in self._faults:
            os._exit(99)
        if "commit-answer-lost" in self._faults and write.WhichOneof("operation") == "update":
            context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, "rehearsed")
        return types.CommitResponse(
            write_results=[types.WriteResult(update_time=now)], commit_time=now
        )

    def batch_get(
        self, request: types.BatchGetDocumentsRequest, context: Any
    ) -> Iterator[types.BatchGetDocumentsResponse]:
        with self._lock:
            self.overlaps += self._creating > 0
        number = self._arrived("BatchGetDocuments", context)
        now = dt.datetime.now(dt.UTC)
        if f"foreign-call-{number}" in self._faults:
            self._change_document(request.documents[0], uid="someone-else")
        for name in request.documents:
            stored = self.documents.get(name)
            if stored is None:
                self._answering(number, context)
                yield types.BatchGetDocumentsResponse(missing=name, read_time=now)
            else:
                document = types.Document.deserialize(base64.b64decode(stored))
                if f"changed-call-{number}" in self._faults:
                    self._change_document(name)
                self._answering(number, context)
                yield types.BatchGetDocumentsResponse(found=document, read_time=now)

    def _change_document(self, name: str, uid: str | None = None) -> None:
        """Someone else writes to the document: it gets a new version."""
        with self._lock:
            document = types.Document.deserialize(base64.b64decode(self.documents[name]))
            if uid is not None:
                document.fields["uid"] = types.Value(string_value=uid)
            document.update_time = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=1)
            raw = types.Document.serialize(document)
            self.documents[name] = base64.b64encode(raw).decode("ascii")
            self._save()

    def run_query(
        self, _request: types.RunQueryRequest, context: Any
    ) -> Iterator[types.RunQueryResponse]:
        number = self._arrived("RunQuery", context)
        if "query-fails" in self._faults:
            context.abort(grpc.StatusCode.UNAVAILABLE, "rehearsed")
        self._answering(number, context)
        yield types.RunQueryResponse(read_time=dt.datetime.now(dt.UTC))

    def serve(self) -> tuple[Any, int]:
        """Start the Firestore stand-in on a free loopback port."""
        unary, stream = grpc.unary_unary_rpc_method_handler, grpc.unary_stream_rpc_method_handler
        handlers = {
            "Commit": unary(
                self.commit, types.CommitRequest.deserialize, types.CommitResponse.serialize
            ),
            "BatchGetDocuments": stream(
                self.batch_get,
                types.BatchGetDocumentsRequest.deserialize,
                types.BatchGetDocumentsResponse.serialize,
            ),
            "RunQuery": stream(
                self.run_query, types.RunQueryRequest.deserialize, types.RunQueryResponse.serialize
            ),
        }
        server = grpc.server(ThreadPoolExecutor(8))
        service = "google.firestore.v1.Firestore"
        server.add_generic_rpc_handlers((grpc.method_handlers_generic_handler(service, handlers),))
        port: int = server.add_insecure_port("127.0.0.1:0")
        self.secure_port = server.add_secure_port("127.0.0.1:0", grpc.local_server_credentials())
        server.start()
        return server, port


def replace_network(
    fake: FakeGoogle, replace: Callable[[Any, str, object], None]
) -> Callable[[], None]:
    """Put ``fake`` below every client library. The live guards are installed on top of
    this, exactly where the real network would be. Returns a function that stops it."""
    server, port = fake.serve()
    open_local_channel = grpc.insecure_channel
    open_secure_channel = grpc.secure_channel
    make_call_credentials = grpc.metadata_call_credentials
    made = threading.local()  # the caller makes its credentials, then its channel

    def send(
        adapter: HTTPAdapter, request: requests.PreparedRequest, *_args: Any, **_kwargs: Any
    ) -> requests.Response:
        fake.http_retries.append(adapter.max_retries.total)
        body: Any = request.body or b""
        raw = body.encode() if isinstance(body, str) else body
        try:
            status, data = fake.answer(request.method or "", request.url or "", raw)
        except NoConnectionError:
            raise requests.ConnectionError("rehearsed") from None
        except AnswerLostError:
            raise requests.ReadTimeout("rehearsed") from None
        status, cache_headers = fake.caching(status, revalidates="If-None-Match" in request.headers)
        content = b"" if status == 304 else json.dumps(data).encode()
        headers = cache_headers | {
            "content-type": "application/json",
            "date": dt.datetime.now(dt.UTC).strftime("%a, %d %b %Y %H:%M:%S GMT"),
        }
        response = HTTPResponse(
            _Body(content), headers=headers, status=status, preload_content=False
        )
        built: requests.Response = adapter.build_response(request, response)
        return built

    def handle_request(transport: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        fake.http_retries.append(getattr(transport._pool, "_retries"))  # noqa: B009 (untyped)
        try:
            status, data = fake.answer(request.method, str(request.url), request.read())
        except NoConnectionError:
            raise httpx.ConnectError("rehearsed") from None
        except AnswerLostError:
            raise httpx.ReadTimeout("rehearsed") from None
        return httpx.Response(status, json=data)

    def metadata_call_credentials(*args: Any, **kwargs: Any) -> Any:
        made.credentials = make_call_credentials(*args, **kwargs)
        return made.credentials

    def secure_channel(_target: str, *_args: Any, options: Any = None, **_kwargs: Any) -> Any:
        if "firestore-tokens" not in fake._faults:
            return open_local_channel(f"127.0.0.1:{port}")
        # gRPC sends call credentials only over a channel it trusts. "Local" credentials
        # make it trust loopback, so google-auth's real token code runs for every call.
        options = list(options or ())
        fake.channel_retries.append(dict(options).get("grpc.enable_retries", 1))
        trusted = grpc.composite_channel_credentials(
            grpc.local_channel_credentials(), made.credentials
        )
        options.append(("grpc.service_config", RETRY_POLICY))
        return open_secure_channel(f"127.0.0.1:{fake.secure_port}", trusted, options=options)

    replace(HTTPAdapter, "send", send)
    replace(httpx.HTTPTransport, "handle_request", handle_request)
    replace(grpc, "secure_channel", secure_channel)
    replace(grpc, "metadata_call_credentials", metadata_call_credentials)
    return lambda: server.stop(None).wait()
