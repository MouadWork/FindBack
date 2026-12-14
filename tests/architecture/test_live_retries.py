"""L1 to L5, L8, L9 and cleanup send each request once: no library may repeat it (offline).

The real firebase-admin, google-auth, requests, urllib3, Firestore and gRPC code runs
here. For HTTP only urllib3's last step, one attempt on the wire, is replaced, so every
retry layer above it is really exercised. Firestore is a gRPC server on loopback. Each
case has a counterpart with retries left on, which shows the test would notice them.
"""

import base64
import io
import json
import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import grpc  # type: ignore[import-untyped]
import httpcore
import httpx
import pytest
import requests
from firebase_admin.exceptions import UnavailableError
from google.auth import crypt
from google.auth import jwt as google_jwt
from tests_live import _gate
from tests_live._allowlist import BlockedError
from tests_live._cleanup import LiveUsers, clean_ledger
from tests_live._firestore_guard import NO_RETRIES
from tests_live._guard import SESSION_SECONDS, Call, LiveGuards, RetryRefusedError, Scope
from tests_live._ledger import Ledger
from tests_live._live_run import live_settings
from urllib3 import HTTPResponse
from urllib3.connectionpool import HTTPConnectionPool
from urllib3.exceptions import NewConnectionError, ProtocolError

from findback_backend.api.container import ServiceContainer
from findback_backend.auth.sessions import AuthUnavailableError, FirebaseAdminAuth
from tests.fakes.google_cloud import PROJECT, FakeGoogle, make_key

UID = "live6b-absent"
TOKEN, LOOKUP = "/token", f"/v1/projects/{PROJECT}/accounts:lookup"
COOKIE_CERTS = "/identitytoolkit/v3/relyingparty/publicKeys"
CREATE_COOKIE = f"/v1/projects/{PROJECT}:createSessionCookie"


def l1_scope(*, retries: bool) -> Scope:
    """L1's calls. The counterpart gets room to repeat, so that only ``retries`` counts."""
    limit = 1 if not retries else 10
    limits = {Call.TOKEN: 2 * limit, Call.LOOKUP: limit, Call.READY_PROBE: limit}
    return Scope(limits, users=lambda: (UID,), retries=retries)


class Wire:
    """Counts attempts per path and answers them; ``answers`` overrides one path."""

    def __init__(self) -> None:
        self.attempts: Counter[str] = Counter()
        self.answers: dict[str, int | type[Exception]] = {}
        self.users: list[dict[str, str]] = []  # what a lookup finds
        self.certificates: dict[str, str] = {}

    def attempt(self, pool: Any, _conn: Any, _method: str, url: str, **_kwargs: Any) -> Any:
        self.attempts[url] += 1
        answer = self.answers.get(url, 200)
        if answer is NewConnectionError:
            raise NewConnectionError(pool, "rehearsed")
        if answer is ProtocolError:
            raise ProtocolError("rehearsed: connection dropped")
        data: dict[str, Any] = {"access_token": "rehearsal", "expires_in": 3600, "kind": "any"}
        if url == LOOKUP and self.users:
            data["users"] = self.users
        if url == COOKIE_CERTS:
            data = dict(self.certificates)
        headers = {"content-type": "application/json"}
        assert isinstance(answer, int)
        body = io.BytesIO(json.dumps(data).encode())
        return HTTPResponse(body, headers=headers, status=answer, preload_content=False)


@pytest.fixture(scope="module")
def key_file(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("key") / "key.json"
    key = {
        "type": "service_account",
        "project_id": PROJECT,
        "private_key_id": "rehearsal",
        "private_key": make_key()[0],
        "client_email": f"rehearsal@{PROJECT}.iam.gserviceaccount.com",
        "token_uri": _gate.GOOGLE_TOKEN_URI,
    }
    path.write_text(json.dumps(key), encoding="ascii")
    return path


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> Wire:
    wire = Wire()

    def make_request(pool: Any, *args: Any, **kwargs: Any) -> Any:
        return wire.attempt(pool, *args, **kwargs)

    monkeypatch.setattr(HTTPConnectionPool, "_make_request", make_request)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)  # the libraries' waits
    return wire


@pytest.fixture
def guards(key_file: Path) -> Iterator[LiveGuards]:
    installed = LiveGuards()
    installed.install()
    installed.use_key_file(key_file)
    try:
        yield installed
    finally:
        installed.uninstall()


def look_up(guards: LiveGuards, *, retries: bool) -> type[Exception] | None:
    """L1's user lookup through the real client; the type of error, if any."""
    users = LiveUsers()
    try:
        with guards.allow(l1_scope(retries=retries)):
            assert not users.exists(UID)
    except Exception as exc:
        return type(exc)
    finally:
        users.close()
    return None


# --- HTTP: the token and the user lookup ----------------------------------------------


def test_successful_lookup_is_two_attempts(wire: Wire, guards: LiveGuards) -> None:
    assert look_up(guards, retries=False) is None
    assert wire.attempts == {TOKEN: 1, LOOKUP: 1}


@pytest.mark.parametrize(
    ("path", "answer", "with_retries"),
    [
        (TOKEN, 500, 3),  # google-auth's own loop
        (TOKEN, 503, 3),
        (TOKEN, 429, 3),
        (TOKEN, NewConnectionError, 4),  # urllib3, as google-auth configures it
        (LOOKUP, 500, 5),  # urllib3, as firebase-admin configures it
        (LOOKUP, 503, 5),
        (LOOKUP, 401, 3),  # google-auth gets another token and repeats
        (LOOKUP, NewConnectionError, 2),
        (LOOKUP, ProtocolError, 2),
    ],
)
def test_failed_request_is_not_repeated(
    wire: Wire,
    guards: LiveGuards,
    path: str,
    answer: int | type[Exception],
    with_retries: int,
) -> None:
    wire.answers[path] = answer
    assert look_up(guards, retries=False) is not None
    assert wire.attempts == ({TOKEN: 1} if path == TOKEN else {TOKEN: 1, LOOKUP: 1})

    wire.attempts.clear()
    look_up(guards, retries=True)
    assert wire.attempts[path] == with_retries


def test_nothing_at_all_is_sent_after_a_failure(wire: Wire, guards: LiveGuards) -> None:
    wire.answers[LOOKUP] = 503
    users = LiveUsers()
    scope = l1_scope(retries=False)
    try:
        with guards.allow(scope):
            with pytest.raises(UnavailableError):
                users.exists(UID)
            for call in Call:
                with pytest.raises(RetryRefusedError):
                    scope.spend(call)
    finally:
        users.close()
    assert wire.attempts == {TOKEN: 1, LOOKUP: 1}


def test_redirect_is_not_followed(wire: Wire, guards: LiveGuards) -> None:
    wire.answers[LOOKUP] = 307
    look_up(guards, retries=False)
    assert wire.attempts == {TOKEN: 1, LOOKUP: 1}


def test_connection_gets_its_own_setting_back(wire: Wire, guards: LiveGuards) -> None:
    del wire
    with requests.Session() as session:
        adapter: Any = requests.adapters.HTTPAdapter(max_retries=3)
        session.mount("https://", adapter)
        before = adapter.max_retries
        url = f"https://identitytoolkit.googleapis.com{LOOKUP}"
        with guards.allow(l1_scope(retries=False)):
            assert session.post(url, json={"localId": [UID]}, timeout=1).status_code == 200
        assert adapter.max_retries is before


def test_l6_and_l7_requests_keep_their_retries(wire: Wire, guards: LiveGuards) -> None:
    """Without a scope the guard passes the request on exactly as it was configured."""
    del guards
    wire.answers[TOKEN] = NewConnectionError
    with requests.Session() as session:
        session.mount("https://", requests.adapters.HTTPAdapter(max_retries=3))
        with pytest.raises(requests.ConnectionError):
            session.post(_gate.GOOGLE_TOKEN_URI, data={"a": "b"}, timeout=1)
    assert wire.attempts == {TOKEN: 4}


# --- L2: sign-in, certificates and cleanup --------------------------------------------

DELETE = f"/v1/projects/{PROJECT}/accounts:delete"
CERTS = "/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"
SIGN_IN_URL = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken"


@pytest.mark.parametrize("answer", [500, 503, 429, NewConnectionError, ProtocolError])
def test_failed_certificate_download_is_not_repeated(
    wire: Wire, guards: LiveGuards, answer: int | type[Exception]
) -> None:
    now = int(time.time())
    claims = {
        "iss": f"https://securetoken.google.com/{PROJECT}",
        "aud": PROJECT,
        "sub": UID,
        "iat": now,
        "exp": now + 60,
    }
    signer = crypt.RSASigner.from_string(make_key()[0], "kid")  # type: ignore[no-untyped-call]
    id_token = google_jwt.encode(signer, claims).decode("ascii")  # type: ignore[no-untyped-call]
    wire.answers[CERTS] = answer
    auth = FirebaseAdminAuth(PROJECT, uses_emulator=False)
    scope = Scope({Call.TOKEN: 9, Call.ID_CERTS: 9, Call.LOOKUP: 9}, retries=False)
    try:
        with guards.allow(scope), pytest.raises(AuthUnavailableError):
            auth.verify_id_token(id_token)
    finally:
        auth.close()
    assert wire.attempts == {CERTS: 1}


@pytest.mark.parametrize(
    ("path", "answer"),
    [
        (path, answer)
        for path in (TOKEN, LOOKUP, DELETE)
        for answer in (500, 503, 401, NewConnectionError, ProtocolError)
    ],
)
def test_failed_cleanup_request_is_not_repeated(
    wire: Wire, guards: LiveGuards, tmp_path: Path, path: str, answer: int | type[Exception]
) -> None:
    ledger = Ledger.create(tmp_path)
    uid = ledger.uid("core")
    ledger.plan("user", uid)
    ledger.created("user", uid)
    wire.users = [{"localId": uid}]
    wire.answers[path] = answer
    (problem,), _scope = clean_ledger(ledger, guards)
    assert problem.startswith(f"users/{uid}: ")
    order = [TOKEN, LOOKUP, DELETE]
    assert wire.attempts == dict.fromkeys(order[: order.index(path) + 1], 1)
    assert Ledger.load(ledger.path).pending("user") == (uid,)


# --- L3 and L4: creating and checking a session cookie --------------------------------


def signed_token(issuer: str, private_key: str) -> str:
    now = int(time.time())
    claims = {"iss": issuer, "aud": PROJECT, "sub": UID, "iat": now, "exp": now + 60}
    signer = crypt.RSASigner.from_string(private_key, "kid")  # type: ignore[no-untyped-call]
    token: bytes = google_jwt.encode(signer, claims)  # type: ignore[no-untyped-call]
    return token.decode("ascii")


def session_attempts(wire: Wire, guards: LiveGuards, step: str, *, retries: bool) -> dict[str, int]:
    """What goes out for one failing step, through the app's own adapter."""
    wire.attempts.clear()
    private_key, certificate = make_key()
    wire.certificates = {"kid": certificate}
    calls = (Call.TOKEN, Call.CREATE_COOKIE, Call.COOKIE_CERTS, Call.LOOKUP)
    scope = Scope(dict.fromkeys(calls, 9), users=lambda: (UID,), retries=retries)
    auth = FirebaseAdminAuth(PROJECT, uses_emulator=False)
    id_token = signed_token(f"https://securetoken.google.com/{PROJECT}", private_key)
    cookie = signed_token(f"https://session.firebase.google.com/{PROJECT}", private_key)

    def send() -> object:
        if step == "create":
            return auth.create_session_cookie(id_token, SESSION_SECONDS)
        return auth.verify_session_cookie(cookie)

    try:
        with guards.allow(scope), pytest.raises((AuthUnavailableError, BlockedError)):
            send()
    finally:
        auth.close()
    return dict(wire.attempts)


@pytest.mark.parametrize(
    ("answer", "with_retries"),
    [(500, 5), (503, 5), (401, 3), (429, 1), (NewConnectionError, 2), (ProtocolError, 2)],
)
@pytest.mark.parametrize(
    ("step", "path", "before"),
    [("create", CREATE_COOKIE, [TOKEN]), ("check", LOOKUP, [COOKIE_CERTS, TOKEN])],
)
def test_failed_session_request_is_not_repeated(
    wire: Wire,
    guards: LiveGuards,
    step: str,
    path: str,
    before: list[str],
    answer: int | type[Exception],
    with_retries: int,
) -> None:
    wire.answers[path] = answer
    once = session_attempts(wire, guards, step, retries=False)
    assert once == dict.fromkeys([*before, path], 1)
    assert session_attempts(wire, guards, step, retries=True)[path] == with_retries


@pytest.mark.parametrize("answer", [500, 503, 429, NewConnectionError])
@pytest.mark.parametrize(("step", "before"), [("create", []), ("check", [COOKIE_CERTS])])
def test_failed_token_for_a_session_request_is_not_repeated(
    wire: Wire,
    guards: LiveGuards,
    step: str,
    before: list[str],
    answer: int | type[Exception],
) -> None:
    wire.answers[TOKEN] = answer
    once = session_attempts(wire, guards, step, retries=False)
    assert once == dict.fromkeys([*before, TOKEN], 1)
    assert session_attempts(wire, guards, step, retries=True)[TOKEN] > 1


@pytest.mark.parametrize("answer", [500, 503, 401, 429, NewConnectionError, ProtocolError])
def test_failed_cookie_certificate_download_is_not_repeated(
    wire: Wire, guards: LiveGuards, answer: int | type[Exception]
) -> None:
    wire.answers[COOKIE_CERTS] = answer
    assert session_attempts(wire, guards, "check", retries=False) == {COOKIE_CERTS: 1}


# --- L5: revoking, disabling and deleting a user --------------------------------------

UPDATE = f"/v1/projects/{PROJECT}/accounts:update"


def change_attempts(
    wire: Wire, guards: LiveGuards, change: str, *, retries: bool
) -> dict[str, int]:
    """What goes out for one failing change, through the same code as in L5."""
    wire.attempts.clear()
    calls = (Call.TOKEN, Call.UPDATE, Call.DELETE, Call.LOOKUP)
    scope = Scope(dict.fromkeys(calls, 9), users=lambda: (UID,), retries=retries)
    auth, users = FirebaseAdminAuth(PROJECT, uses_emulator=False), LiveUsers()
    changes = {
        "revoke": auth.revoke_refresh_tokens,  # the app's own logout
        "disable": users.disable,
        "delete": users.delete,
    }
    try:
        with guards.allow(scope), pytest.raises(Exception):  # noqa: B017, PT011 (any error)
            changes[change](UID)
    finally:
        auth.close()
        users.close()
    return dict(wire.attempts)


@pytest.mark.parametrize(
    ("answer", "with_retries"),
    [(500, 5), (503, 5), (401, 3), (429, 1), (NewConnectionError, 2), (ProtocolError, 2)],
)
@pytest.mark.parametrize(
    ("change", "path"), [("revoke", UPDATE), ("disable", UPDATE), ("delete", DELETE)]
)
def test_failed_change_is_not_repeated(
    wire: Wire,
    guards: LiveGuards,
    change: str,
    path: str,
    answer: int | type[Exception],
    with_retries: int,
) -> None:
    wire.answers[path] = answer
    assert change_attempts(wire, guards, change, retries=False) == {TOKEN: 1, path: 1}
    assert change_attempts(wire, guards, change, retries=True)[path] == with_retries


@pytest.mark.parametrize("change", ["revoke", "disable", "delete"])
@pytest.mark.parametrize("answer", [500, 503, 429, NewConnectionError])
def test_failed_token_for_a_change_is_not_repeated(
    wire: Wire, guards: LiveGuards, change: str, answer: int | type[Exception]
) -> None:
    wire.answers[TOKEN] = answer
    assert change_attempts(wire, guards, change, retries=False) == {TOKEN: 1}
    assert change_attempts(wire, guards, change, retries=True)[TOKEN] > 1


# --- cleanup with several records -----------------------------------------------------


def test_failed_deletion_would_be_repeated_with_retries(wire: Wire, guards: LiveGuards) -> None:
    wire.answers[DELETE] = 503
    users = LiveUsers()
    limits = {Call.TOKEN: 1, Call.DELETE: 1}
    try:
        with guards.allow(Scope(limits, users=lambda: (UID,))), pytest.raises(UnavailableError):
            users.delete(UID)
    finally:
        users.close()
    assert wire.attempts[DELETE] == 5


def test_each_record_gets_its_own_single_attempt(
    wire: Wire, guards: LiveGuards, tmp_path: Path
) -> None:
    ledger = Ledger.create(tmp_path)
    for scenario in ("first", "second"):
        ledger.plan("user", ledger.uid(scenario))
        ledger.created("user", ledger.uid(scenario))
    wire.users = [{"localId": "any"}]
    wire.answers[DELETE] = 503
    problems, _scope = clean_ledger(ledger, guards)
    assert len(problems) == 2
    assert wire.attempts == {TOKEN: 1, LOOKUP: 2, DELETE: 2}


@pytest.mark.parametrize("failure", [httpcore.ConnectError, httpcore.ConnectTimeout])
def test_failed_sign_in_connection_is_not_repeated(
    guards: LiveGuards, monkeypatch: pytest.MonkeyPatch, failure: type[Exception]
) -> None:
    attempts: list[str] = []

    def connect_tcp(_backend: object, host: str, *_args: object, **_kwargs: object) -> Any:
        attempts.append(host)
        raise failure("rehearsed")

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", connect_tcp)
    sign_in_and_fail(guards, httpx.TransportError)
    assert attempts == ["identitytoolkit.googleapis.com"]


@pytest.mark.parametrize("answer", [307, 400, 401, 429, 500, 503, httpcore.ReadTimeout])
def test_failed_sign_in_request_is_not_repeated(
    guards: LiveGuards, monkeypatch: pytest.MonkeyPatch, answer: int | type[Exception]
) -> None:
    attempts: list[bytes] = []

    def handle_request(_pool: object, request: httpcore.Request) -> httpcore.Response:
        attempts.append(request.url.target)
        if isinstance(answer, int):
            return httpcore.Response(answer, headers=[(b"location", b"/v1/other")], content=b"{}")
        raise answer("rehearsed")

    monkeypatch.setattr(httpcore.ConnectionPool, "handle_request", handle_request)
    sign_in_and_fail(guards, httpx.HTTPError)
    assert attempts == [b"/v1/accounts:signInWithCustomToken"]


def sign_in_and_fail(guards: LiveGuards, expected: type[Exception]) -> None:
    """L2's sign-in request, sent the same way as ``LiveRun.sign_in``."""
    payload = base64.urlsafe_b64encode(json.dumps({"uid": UID}).encode()).rstrip(b"=").decode()
    body = {"token": f"e30.{payload}.c2ln", "returnSecureToken": True}
    scope = Scope({Call.SIGN_IN: 9, Call.LOOKUP: 9}, users=lambda: (UID,), retries=False)
    with guards.allow(scope), httpx.Client(timeout=1, trust_env=False) as client:
        with pytest.raises(expected):
            client.post(SIGN_IN_URL, json=body).raise_for_status()
        with pytest.raises(RetryRefusedError):
            client.post(SIGN_IN_URL, json=body)


# --- Firestore ------------------------------------------------------------------------

# A retry policy like one a server could announce; gRPC applies it inside the channel.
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
                    "retryableStatusCodes": ["UNAVAILABLE"],
                },
            }
        ]
    }
)


@pytest.fixture
def firestore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGoogle]:
    """Firestore that always fails, behind a channel that has a retry policy."""
    fake = FakeGoogle(tmp_path / "google.json", frozenset({"query-fails"}))
    server, port = fake.serve()
    open_local_channel = grpc.insecure_channel

    def secure_channel(_target: str, *_args: Any, options: Any = (), **_kwargs: Any) -> Any:
        policy = ("grpc.service_config", RETRY_POLICY)
        return open_local_channel(f"127.0.0.1:{port}", options=[*options, policy])

    monkeypatch.setattr(grpc, "secure_channel", secure_channel)
    yield fake
    server.stop(None).wait()


@pytest.mark.parametrize(("retries", "queries"), [(False, 1), (True, 3)])
def test_failed_firestore_query_is_not_repeated(
    firestore: FakeGoogle, key_file: Path, *, retries: bool, queries: int
) -> None:
    guards = LiveGuards()
    guards.install()
    guards.use_key_file(key_file)
    services = ServiceContainer(live_settings())
    try:
        with guards.allow(l1_scope(retries=retries)), pytest.raises(Exception):  # noqa: B017, PT011 (any error)
            services.ping()
    finally:
        services.close()
        guards.uninstall()
    assert firestore.calls == ["RunQuery"] * queries


def test_channel_opened_with_retries_is_refused(firestore: FakeGoogle, key_file: Path) -> None:
    guards = LiveGuards()
    guards.install()
    guards.use_key_file(key_file)
    services = ServiceContainer(live_settings())
    try:
        with guards.allow(l1_scope(retries=True)), pytest.raises(Exception):  # noqa: B017, PT011 (any error)
            services.ping()
        before = len(firestore.calls)
        with (
            guards.allow(l1_scope(retries=False)),
            pytest.raises(BlockedError, match="opened with retries"),
        ):
            services.ping()
    finally:
        services.close()
        guards.uninstall()
    assert len(firestore.calls) == before


def test_other_channel_options_are_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[Any] = []

    def secure_channel(*_args: Any, options: Any = None, **_kwargs: Any) -> Any:
        opened.append(options)
        raise ConnectionError("rehearsed")

    monkeypatch.setattr(grpc, "secure_channel", secure_channel)
    guards = LiveGuards()
    guards.install()
    try:
        for retries in (False, True):
            with guards.allow(l1_scope(retries=retries)), pytest.raises(ConnectionError):
                grpc.secure_channel("firestore.googleapis.com", None, options=[("a", 1)])
    finally:
        guards.uninstall()
    assert opened == [[("a", 1), NO_RETRIES], [("a", 1)]]
