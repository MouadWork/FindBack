"""The guards, ledger and cleanup of the live checks that go beyond L6 and L7 (offline).

Nothing here can reach Google: the rules are called directly, or the guards are
installed on top of this suite's own network guard, which stays in place underneath.
"""

import asyncio
import base64
import datetime as dt
import json
import os
import socket
import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import grpc  # type: ignore[import-untyped]
import httpx
import pytest
import requests
from google.cloud.firestore_v1 import types
from pydantic import ValidationError
from tests_live import _gate
from tests_live._allowlist import ENDPOINTS, BlockedError, SocketGuard
from tests_live._cleanup import clean_records, cleanup_scope
from tests_live._firestore_guard import DATABASE, READY_PROBE, SERVICE, TICKETS, check_firestore
from tests_live._gate import VERIFICATION_PROJECT, LiveConfig, LiveSuiteRefusedError
from tests_live._guard import SESSION_SECONDS, Call, LiveGuards, Scope
from tests_live._ledger import Ledger, LedgerError, pending_ledgers
from tests_live._live_run import LiveRun, live_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
UID = "live6b-0123456789ab-core"
PREFIX = "live6b-0123456789ab-"
DOC = "a" * 64
IDENTITY = "https://identitytoolkit.googleapis.com/v1"
ADMIN = f"{IDENTITY}/projects/{VERIFICATION_PROJECT}"
COOKIE_CERTS = "https://www.googleapis.com/identitytoolkit/v3/relyingparty/publicKeys"


def generous(**changes: Any) -> Scope:
    """Every call allowed many times, so that only the rule under test can refuse."""
    allowed: dict[str, Any] = {
        "users": lambda: (UID,),
        "documents": lambda: (DOC,),
        "uid_prefix": PREFIX,
    }
    return Scope(dict.fromkeys(Call, 100), **(allowed | changes))


def token(**claims: Any) -> str:
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"e30.{body}.c2ln"


# --- the gate -------------------------------------------------------------------------


def config(project: str = VERIFICATION_PROJECT) -> LiveConfig:
    return LiveConfig(project, "client", Path("key.json"), None, None)


def test_without_new_opt_ins_the_configuration_is_unchanged() -> None:
    before = config("findback-any-project")
    assert _gate.allow_verification_checks(before, {}, REPO_ROOT) is before
    assert (before.reads_allowed, before.ledger_dir) == (False, None)


def test_reads_and_writes_are_separate_opt_ins(tmp_path: Path) -> None:
    reads = _gate.allow_verification_checks(config(), {_gate.ALLOW_READS: "1"}, REPO_ROOT)
    assert (reads.reads_allowed, reads.ledger_dir) == (True, None)
    environ = {_gate.ALLOW_WRITES: "1", _gate.LEDGER_DIR: str(tmp_path)}
    writes = _gate.allow_verification_checks(config(), environ, REPO_ROOT)
    assert (writes.reads_allowed, writes.ledger_dir) == (False, tmp_path)


@pytest.mark.parametrize("project", ["findback-campus-prod", "findback", "findback-verification2"])
@pytest.mark.parametrize("opt_in", [_gate.ALLOW_READS, _gate.ALLOW_WRITES])
def test_any_other_project_is_refused(tmp_path: Path, opt_in: str, project: str) -> None:
    environ = {opt_in: "1", _gate.LEDGER_DIR: str(tmp_path)}
    with pytest.raises(LiveSuiteRefusedError, match="only against the verification project"):
        _gate.allow_verification_checks(config(project), environ, REPO_ROOT)


@pytest.mark.parametrize("value", ["true", "yes", "0", "2"])
def test_unclear_opt_in_is_refused(tmp_path: Path, value: str) -> None:
    environ = {_gate.ALLOW_WRITES: value, _gate.LEDGER_DIR: str(tmp_path)}
    with pytest.raises(LiveSuiteRefusedError, match="must be 1 or unset"):
        _gate.allow_verification_checks(config(), environ, REPO_ROOT)


def test_writing_needs_a_ledger_folder_outside_the_repository(tmp_path: Path) -> None:
    for folder in (None, str(tmp_path / "absent")):
        environ = {_gate.ALLOW_WRITES: "1"}
        if folder is not None:
            environ[_gate.LEDGER_DIR] = folder
        with pytest.raises(LiveSuiteRefusedError, match="does not name an existing folder"):
            _gate.allow_verification_checks(config(), environ, REPO_ROOT)
    environ = {_gate.ALLOW_WRITES: "1", _gate.LEDGER_DIR: str(REPO_ROOT / "tests_live")}
    with pytest.raises(LiveSuiteRefusedError, match="inside the repository"):
        _gate.allow_verification_checks(config(), environ, REPO_ROOT)


@pytest.mark.parametrize("name", [*sorted(_gate.FORBIDDEN_VARS), "GRPC_PROXY", "grpc_proxy"])
def test_variables_that_redirect_or_log_requests_are_refused(name: str) -> None:
    with pytest.raises(LiveSuiteRefusedError) as refused:
        _gate.load_live_config({_gate.OPT_IN: "1", name: "value"}, REPO_ROOT, proxies={})
    expected = "a proxy is configured" if "proxy" in name.lower() else f"{name} must not be set"
    assert expected in str(refused.value)


# --- the settings of L1, L8 and L9 ----------------------------------------------------


def test_live_settings_ignore_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDBACK_ENV", "dev")
    monkeypatch.setenv("FINDBACK_FIREBASE_PROJECT_ID", "findback-campus-prod")
    monkeypatch.setenv("FINDBACK_GEMINI_API_KEY", "value")
    settings = live_settings()
    assert settings.env == "prod"
    assert settings.firebase_project_id == VERIFICATION_PROJECT
    assert settings.gemini_api_key is None
    assert settings.token_signing_key != live_settings().token_signing_key


def test_live_settings_refuse_an_emulator(emulator_env: dict[str, str]) -> None:
    assert emulator_env
    with pytest.raises(ValidationError, match="emulator"):
        live_settings()


# --- HTTP rules -----------------------------------------------------------------------

GOOD: list[tuple[str, str, Any]] = [
    ("POST", f"{IDENTITY}/accounts:signInWithCustomToken", {"token": token(uid=UID)}),
    ("POST", f"{ADMIN}/accounts:lookup", {"localId": [UID]}),
    ("POST", f"{ADMIN}/accounts:update", {"localId": UID, "validSince": 1}),
    ("POST", f"{ADMIN}/accounts:update", {"localId": UID, "disableUser": True}),
    ("POST", f"{ADMIN}/accounts:delete", {"localId": UID}),
    (
        "POST",
        f"{ADMIN}:createSessionCookie",
        {"idToken": token(sub=UID, aud=VERIFICATION_PROJECT), "validDuration": SESSION_SECONDS},
    ),
]
GOOD[0][2]["returnSecureToken"] = True


@pytest.mark.parametrize(("method", "url", "data"), GOOD)
def test_expected_requests_are_allowed_once_listed(method: str, url: str, data: Any) -> None:
    generous().check_http(method, url, json.dumps(data).encode())
    with pytest.raises(BlockedError, match="over its limit"):
        Scope({}, users=lambda: (UID,)).check_http(method, url, json.dumps(data).encode())


BLOCKED_URLS = [
    # other hosts, schemes and ports
    ("POST", "https://firestore.googleapis.com/v1/projects/p/databases/(default)/documents"),
    ("POST", "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/a:signJwt"),
    ("GET", "http://metadata.google.internal/computeMetadata/v1/project/project-id"),
    ("POST", f"{ADMIN}/accounts:delete".replace("https", "http")),
    ("POST", f"{ADMIN}/accounts:delete".replace(".com", ".com:8443")),
    ("POST", f"{ADMIN}/accounts:delete".replace(".com", ".com.evil.example")),
    # other projects, including the one a production setting could name
    ("POST", f"{IDENTITY}/projects/findback-campus-prod/accounts:delete"),
    ("POST", f"{IDENTITY}/projects/findback-verification2/accounts:delete"),
    ("POST", f"{IDENTITY}/projects/{VERIFICATION_PROJECT}/../other/accounts:delete"),
    # bulk, listing and other administration
    ("POST", f"{ADMIN}/accounts:batchDelete"),
    ("POST", f"{ADMIN}/accounts:batchCreate"),
    ("GET", f"{ADMIN}/accounts:batchGet"),
    ("POST", f"{ADMIN}/accounts:sendOobCode"),
    ("POST", f"{ADMIN}/accounts"),
    ("POST", f"{ADMIN}/tenants/t/accounts:delete"),
    ("POST", f"{IDENTITY}/accounts:signUp"),
    # right address, wrong method or an extra query
    ("DELETE", f"{ADMIN}/accounts:delete"),
    ("POST", f"{ADMIN}/accounts:delete?key=value"),
    ("POST", COOKIE_CERTS),
]


@pytest.mark.parametrize(("method", "url"), BLOCKED_URLS)
def test_other_addresses_and_projects_are_refused(method: str, url: str) -> None:
    with pytest.raises(BlockedError, match="outside the live allowlist"):
        generous().check_http(method, url, b'{"localId": "live6b-0123456789ab-core"}')


OTHER = "someone-else"
BLOCKED_BODIES: list[tuple[str, Any]] = [
    # other users
    ("/accounts:lookup", {"localId": [OTHER]}),
    ("/accounts:update", {"localId": OTHER, "disableUser": True}),
    ("/accounts:delete", {"localId": OTHER}),
    ("/accounts:delete", {}),
    # more than one user, or another way to name one
    ("/accounts:lookup", {"localId": [UID, OTHER]}),
    ("/accounts:lookup", {"email": ["someone@example.com"]}),
    ("/accounts:lookup", {"localId": [UID], "email": ["someone@example.com"]}),
    ("/accounts:delete", {"localId": [UID]}),
    # other changes
    ("/accounts:update", {"localId": UID}),
    ("/accounts:update", {"localId": UID, "disableUser": False}),
    ("/accounts:update", {"localId": UID, "disableUser": 1}),
    ("/accounts:update", {"localId": UID, "password": "value"}),
    ("/accounts:update", {"localId": UID, "validSince": 1, "customAttributes": "{}"}),
    ("/accounts:update", {"localId": UID, "validSince": True}),
    # sessions for others, other projects or longer
    (":createSessionCookie", {"idToken": "nonsense", "validDuration": 300}),
    (":createSessionCookie", {"idToken": token(sub=OTHER), "validDuration": 300}),
    (":createSessionCookie", {"idToken": token(sub=UID, aud="other"), "validDuration": 300}),
    (
        ":createSessionCookie",
        {"idToken": token(sub=UID, aud=VERIFICATION_PROJECT), "validDuration": 301},
    ),
    # not an object at all
    ("/accounts:delete", [UID]),
    ("/accounts:delete", "text"),
]


@pytest.mark.parametrize(("path", "data"), BLOCKED_BODIES)
def test_other_users_and_changes_are_refused(path: str, data: Any) -> None:
    scope = generous()
    with pytest.raises(BlockedError):
        scope.check_http("POST", ADMIN + path, json.dumps(data).encode())
    assert not scope.used


def test_other_unusual_bodies_are_refused() -> None:
    scope = generous()
    sign_in = f"{IDENTITY}/accounts:signInWithCustomToken"
    refused: list[tuple[str, str, bytes]] = [
        ("POST", sign_in, json.dumps({"token": token(uid=OTHER)}).encode()),
        ("POST", sign_in, json.dumps({"token": token(uid=UID), "tenantId": "t"}).encode()),
        ("POST", sign_in, json.dumps({"token": token()}).encode()),
        ("POST", f"{ADMIN}/accounts:delete", b'{"localId": "%s", "localId": "x"}' % UID.encode()),
        ("POST", f"{ADMIN}/accounts:delete", b"\xff"),
        ("POST", _gate.GOOGLE_TOKEN_URI, b"grant_type=authorization_code&code=x"),
        ("POST", _gate.GOOGLE_TOKEN_URI, b"grant_type=other&assertion=x"),
        ("GET", COOKIE_CERTS, b"body"),
    ]
    for method, url, body in refused:
        with pytest.raises(BlockedError):
            scope.check_http(method, url, body)
    assert not scope.used


def test_nothing_can_be_created_before_it_is_in_the_ledger(tmp_path: Path) -> None:
    ledger = Ledger.create(tmp_path)
    scope = generous(users=lambda: ledger.ids("user"), documents=lambda: ledger.ids("document"))
    uid = ledger.uid("core")
    body = json.dumps({"token": token(uid=uid), "returnSecureToken": True}).encode()
    url = f"{IDENTITY}/accounts:signInWithCustomToken"
    with pytest.raises(BlockedError, match="outside this run"):
        scope.check_http("POST", url, body)
    ledger.plan("user", uid)
    scope.check_http("POST", url, body)


# --- Firestore rules ------------------------------------------------------------------

NOW = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)


def ticket(name: str = TICKETS + DOC, uid: str = PREFIX + "x", **more: Any) -> types.Document:
    fields = {
        "uid": types.Value(string_value=uid),
        "expiresAt": types.Value(timestamp_value=NOW),
        "consumedAt": types.Value(timestamp_value=NOW),
    }
    return types.Document(name=name, fields=fields | more)


ABSENT = types.Precondition(exists=False)
VERSION = types.Precondition(update_time=NOW)


def commit(*writes: types.Write, **more: Any) -> types.CommitRequest:
    return types.CommitRequest(**({"database": DATABASE, "writes": writes} | more))


def read(*names: str, **more: Any) -> types.BatchGetDocumentsRequest:
    return types.BatchGetDocumentsRequest(**({"database": DATABASE, "documents": names} | more))


CREATE = types.Write(update=ticket(), current_document=ABSENT)
DELETE = types.Write(delete=TICKETS + DOC, current_document=VERSION)


@pytest.mark.parametrize(
    ("method", "request_"),
    [
        ("Commit", commit(CREATE)),
        ("Commit", commit(DELETE)),
        ("BatchGetDocuments", read(TICKETS + DOC)),
        ("RunQuery", READY_PROBE),
    ],
)
def test_expected_firestore_calls_are_allowed_once_listed(method: str, request_: object) -> None:
    check_firestore(generous(), SERVICE + method, request_)
    none_listed = Scope({}, documents=lambda: (DOC,), uid_prefix=PREFIX)
    with pytest.raises(BlockedError, match="over its limit"):
        check_firestore(none_listed, SERVICE + method, request_)
    with pytest.raises(BlockedError, match="not allowed here"):
        check_firestore(None, SERVICE + method, request_)


OTHER_DB = "projects/findback-campus-prod/databases/(default)"
OTHER_DOC = TICKETS + "b" * 64
ITEM = f"{DATABASE}/documents/items/{DOC}"
BLOCKED_FIRESTORE: list[tuple[str, object]] = [
    # other projects, databases, collections and documents
    ("Commit", commit(CREATE, database=OTHER_DB)),
    ("Commit", commit(CREATE, database=DATABASE.replace("(default)", "other"))),
    (
        "Commit",
        commit(
            types.Write(
                update=ticket(f"{OTHER_DB}/documents/authTickets/{DOC}"), current_document=ABSENT
            )
        ),
    ),
    ("Commit", commit(types.Write(update=ticket(OTHER_DOC), current_document=ABSENT))),
    ("Commit", commit(types.Write(update=ticket(ITEM), current_document=ABSENT))),
    ("Commit", commit(types.Write(delete=OTHER_DOC, current_document=VERSION))),
    ("Commit", commit(types.Write(delete=ITEM, current_document=VERSION))),
    ("Commit", commit(types.Write(delete=f"{TICKETS}{DOC}/sub/x", current_document=VERSION))),
    ("BatchGetDocuments", read(OTHER_DOC)),
    ("BatchGetDocuments", read(ITEM)),
    ("BatchGetDocuments", read(TICKETS + DOC, database=OTHER_DB)),
    # writes the app and the cleanup never make
    ("Commit", commit()),
    ("Commit", commit(CREATE, DELETE)),
    ("Commit", commit(CREATE, transaction=b"t")),
    ("Commit", commit(types.Write(update=ticket()))),
    ("Commit", commit(types.Write(update=ticket(), current_document=VERSION))),
    ("Commit", commit(types.Write(update=ticket(uid=OTHER), current_document=ABSENT))),
    (
        "Commit",
        commit(
            types.Write(
                update=ticket(token=types.Value(string_value="raw")), current_document=ABSENT
            )
        ),
    ),
    (
        "Commit",
        commit(
            types.Write(
                update=ticket(),
                current_document=ABSENT,
                update_mask=types.DocumentMask(field_paths=["uid"]),
            )
        ),
    ),
    ("Commit", commit(types.Write(delete=TICKETS + DOC))),
    (
        "Commit",
        commit(types.Write(delete=TICKETS + DOC, current_document=types.Precondition(exists=True))),
    ),
    ("Commit", commit(types.Write(transform=types.DocumentTransform(document=TICKETS + DOC)))),
    # reads of more than one document, or in a transaction
    ("BatchGetDocuments", read()),
    ("BatchGetDocuments", read(TICKETS + DOC, TICKETS + DOC)),
    ("BatchGetDocuments", read(TICKETS + DOC, transaction=b"t")),
    ("BatchGetDocuments", read(TICKETS + DOC, new_transaction=types.TransactionOptions())),
    # queries and other methods
    (
        "RunQuery",
        types.RunQueryRequest(
            parent=READY_PROBE.parent,
            structured_query=types.StructuredQuery(
                from_=[types.StructuredQuery.CollectionSelector(collection_id="authTickets")],
                limit=1,
            ),
        ),
    ),
    ("RunQuery", types.RunQueryRequest(parent=READY_PROBE.parent)),
    ("DeleteDocument", types.DeleteDocumentRequest(name=TICKETS + DOC)),
    ("BatchWrite", types.BatchWriteRequest(database=DATABASE, writes=[DELETE])),
    ("ListDocuments", types.ListDocumentsRequest(parent=f"{DATABASE}/documents")),
    ("Commit", object()),
]


@pytest.mark.parametrize(("method", "request_"), BLOCKED_FIRESTORE)
def test_other_firestore_requests_are_refused(method: str, request_: object) -> None:
    scope = generous()
    with pytest.raises(BlockedError):
        check_firestore(scope, SERVICE + method, request_)
    assert not scope.used


# --- the installed guards -------------------------------------------------------------


@pytest.fixture
def guards() -> Iterator[LiveGuards]:
    installed = LiveGuards()
    installed.install()
    try:
        yield installed
    finally:
        installed.uninstall()


def test_every_http_client_is_guarded(guards: LiveGuards) -> None:
    url = f"{ADMIN}/accounts:delete"
    for scope in (None, Scope({})):
        guards.scope = scope
        with requests.Session() as session, pytest.raises(BlockedError):
            session.post(url, json={"localId": UID}, timeout=1)
        with httpx.Client() as client, pytest.raises(BlockedError):
            client.post(url, json={"localId": UID})
        with requests.Session() as session, pytest.raises(BlockedError, match="streamed"):
            session.post(url, data=iter([b"part"]), timeout=1)
    guards.scope = None

    async def send() -> None:
        async with httpx.AsyncClient() as client:
            await client.get("https://www.googleapis.com/oauth2/v1/certs")

    with pytest.raises(BlockedError):
        asyncio.run(send())


@pytest.mark.parametrize(("method", "host", "path"), sorted(ENDPOINTS))
def test_l6_and_l7_endpoints_pass_without_a_scope_only(
    guards: LiveGuards, method: str, host: str, path: str
) -> None:
    guards.check_http(method, f"https://{host}{path}", b"anything")
    if path != "/token":
        with guards.allow(generous()), pytest.raises(BlockedError):
            guards.check_http(method, f"https://{host}{path}", b"{}")


def test_only_firestore_channels_can_be_opened(guards: LiveGuards) -> None:
    del guards
    credentials = grpc.ssl_channel_credentials()
    for target in ("firestore.googleapis.com.evil.example", "pubsub.googleapis.com", "127.0.0.1:1"):
        with pytest.raises(BlockedError):
            grpc.secure_channel(target, credentials)
    for opener in (grpc.insecure_channel, grpc.aio.insecure_channel, grpc.aio.secure_channel):
        with pytest.raises(BlockedError):
            opener("firestore.googleapis.com")


def test_requests_are_checked_inside_the_channel(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    class Channel(grpc.Channel):  # type: ignore[misc]
        """Stands where the real channel would be; records what gets through."""

        def _open(self, method: str, *_args: object, **_kwargs: object) -> Any:
            def call(_request: object, **_options: object) -> Any:
                sent.append(method)
                return iter(())

            return call

        unary_unary = unary_stream = stream_unary = stream_stream = _open

        def subscribe(self, *_args: object, **_kwargs: object) -> None: ...
        def unsubscribe(self, *_args: object) -> None: ...
        def close(self) -> None: ...
        def __enter__(self) -> Any:
            return self

        def __exit__(self, *_args: object) -> None: ...

    monkeypatch.setattr(grpc, "secure_channel", lambda *_args, **_kwargs: Channel())
    guards = LiveGuards()
    guards.install()
    try:
        channel = grpc.secure_channel("firestore.googleapis.com", None)
        opened: dict[str, Callable[..., Any]] = {
            "unary_unary": channel.unary_unary,
            "stream_unary": channel.stream_unary,
        }
        for opener in opened.values():
            with pytest.raises(BlockedError):
                opener(SERVICE + "Commit")(commit(CREATE))
        for opener in (channel.unary_stream, channel.stream_stream):
            with pytest.raises(BlockedError):
                list(opener(SERVICE + "Listen")(iter(())))
        assert not sent
        with guards.allow(generous()):
            list(channel.unary_stream(SERVICE + "RunQuery")(READY_PROBE))
        assert sent == [SERVICE + "RunQuery"]
    finally:
        guards.uninstall()


def test_scopes_do_not_nest_and_end_with_the_block(guards: LiveGuards) -> None:
    def use_and_fail() -> None:
        with guards.allow(generous()):
            with pytest.raises(BlockedError, match="another scope"), guards.allow(generous()):
                pytest.fail("a second scope became active")
            raise RuntimeError("inside")

    with pytest.raises(RuntimeError, match="inside"):
        use_and_fail()
    assert guards.scope is None


def test_guards_must_be_installed_first() -> None:
    guards = LiveGuards()
    with pytest.raises(BlockedError), guards.allow(generous()):
        pytest.fail("a scope became active without guards")
    with pytest.raises(BlockedError):
        guards.use_key_file(Path("key.json"))
    assert _gate.KEY_FILE not in os.environ


def test_uninstall_restores_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    def current() -> list[object]:
        return [
            requests.adapters.HTTPAdapter.send,
            httpx.HTTPTransport.handle_request,
            httpx.AsyncHTTPTransport.handle_async_request,
            grpc.secure_channel,
            grpc.insecure_channel,
            socket.getaddrinfo,
            socket.socketpair,
            socket.socket.connect,
            os.environ.get(_gate.KEY_FILE),
        ]

    for earlier in (None, "earlier.json"):
        if earlier is not None:
            monkeypatch.setenv(_gate.KEY_FILE, earlier)
        before = current()
        guards = LiveGuards()
        guards.install()
        guards.install()  # no effect
        guards.use_key_file(Path("key.json"))
        assert os.environ[_gate.KEY_FILE] == "key.json"
        guards.uninstall()
        assert current() == before


# --- the loopback exception -----------------------------------------------------------


def test_event_loops_work_but_other_loopback_connections_do_not(guards: LiveGuards) -> None:
    del guards
    asyncio.run(asyncio.sleep(0))
    left, right = socket.socketpair()
    left.close()
    right.close()
    with (
        socket.create_server(("127.0.0.1", 0)) as server,
        socket.socket() as client,
        pytest.raises(BlockedError),
    ):
        client.connect(server.getsockname())


def test_the_exception_covers_loopback_and_its_own_thread_only() -> None:
    guard = SocketGuard()
    connected: list[object] = []
    connect = guard.connecting(lambda _sock, address: connected.append(address))
    outcomes: list[str] = []

    def attempt(address: object) -> None:
        try:
            connect(None, address)
            outcomes.append("connected")
        except BlockedError:
            outcomes.append("blocked")

    def during_the_pair() -> None:
        attempt(("127.0.0.1", 1))
        attempt(("192.0.2.1", 443))
        attempt("pipe")
        other = threading.Thread(target=attempt, args=(("127.0.0.1", 1),))
        other.start()
        other.join()
        raise OSError("pair failed")

    with pytest.raises(OSError, match="pair failed"):
        guard.pairing(during_the_pair)()
    attempt(("127.0.0.1", 1))
    assert outcomes == ["connected", "blocked", "blocked", "blocked", "blocked"]
    assert connected == [("127.0.0.1", 1)]


# --- the ledger -----------------------------------------------------------------------


def test_ledger_is_on_disk_before_the_caller_continues(tmp_path: Path) -> None:
    ledger = Ledger.create(tmp_path)
    uid = ledger.uid("core")
    ledger.plan("user", uid)
    ledger.plan("document", DOC)
    ledger.created("document", DOC)
    again = Ledger.load(ledger.path)  # what a new process would see
    assert again.pending("user") == (uid,)
    assert again.pending("document") == (DOC,)
    assert not again.was_created("user", uid)
    assert again.was_created("document", DOC)
    again.clean("user", uid)
    assert [entry.run for entry in pending_ledgers(tmp_path)] == [ledger.run]
    again.clean("document", DOC)
    assert pending_ledgers(tmp_path) == []
    assert Ledger.load(ledger.path).ids("user") == {uid}


def test_every_entry_is_flushed_to_the_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    synced: list[int] = []
    real = os.fsync

    def fsync(number: int) -> None:
        synced.append(number)
        real(number)

    monkeypatch.setattr(os, "fsync", fsync)
    ledger = Ledger.create(tmp_path)
    ledger.plan("user", ledger.uid("core"))
    assert len(synced) == 2


def test_record_is_not_usable_if_it_could_not_be_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = Ledger.create(tmp_path)

    def full(_number: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(OSError, match="disk full"):
        ledger.plan("user", ledger.uid("core"))
    assert not ledger.ids("user")  # so the guard refuses to create it


def test_crash_at_any_byte_never_loses_a_finished_entry(tmp_path: Path) -> None:
    ledger = Ledger.create(tmp_path)
    first, second = ledger.uid("first"), ledger.uid("second")
    ledger.plan("user", first)
    finished = len(ledger.path.read_bytes())
    ledger.plan("user", second)
    raw = ledger.path.read_bytes()
    for size in range(len(raw) + 1):
        ledger.path.write_bytes(raw[:size])
        loaded = Ledger.load(ledger.path)
        assert (first in loaded.ids("user")) == (size >= finished)
        assert (second in loaded.ids("user")) == (size == len(raw))
        if loaded.ids("user"):  # writing can continue after the torn line is dropped
            loaded.clean("user", first)
            assert first not in Ledger.load(ledger.path).pending("user")


def test_ledger_takes_only_ids_of_its_own_run(tmp_path: Path) -> None:
    ledger = Ledger.create(tmp_path)
    for kind, record_id in (
        ("user", OTHER),
        ("user", "live6b-ffffffffffff-core"),
        ("user", ledger.uid_prefix),
        ("user", ledger.uid_prefix + "Core/x"),
        ("document", "not-a-hash"),
        ("document", f"{DOC}/sub"),
        ("collection", DOC),
    ):
        with pytest.raises(LedgerError):
            ledger.plan(kind, record_id)  # type: ignore[arg-type]
    with pytest.raises(LedgerError):
        ledger.uid("not valid")
    with pytest.raises(LedgerError, match="not recorded"):
        ledger.clean("document", DOC)
    ledger.plan("document", DOC)
    with pytest.raises(LedgerError, match="already"):
        ledger.plan("document", DOC)


@pytest.mark.parametrize(
    "lines",
    [
        ["not json"],
        ["[]"],
        ['{"run": "0123456789ab", "project": "findback-campus-prod"}'],
        ['{"run": "ffffffffffff", "project": "findback-verification"}'],
        ["HEADER", '{"kind": "user", "id": "someone-else", "event": "planned"}'],
        ["HEADER", '{"kind": "user", "id": "live6b-0123456789ab-core", "event": "other"}'],
        ["HEADER", '{"kind": "user", "id": "live6b-0123456789ab-core"}'],
        ["HEADER", "[]"],
        ["HEADER", "\u00e9"],
    ],
)
def test_changed_or_damaged_ledger_is_refused(tmp_path: Path, lines: list[str]) -> None:
    header = '{"run": "0123456789ab", "project": "findback-verification"}'
    path = tmp_path / "live6b-0123456789ab.jsonl"
    text = "\n".join(header if line == "HEADER" else line for line in lines) + "\n"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(LedgerError):
        pending_ledgers(tmp_path)


def test_unexpected_ledger_name_is_refused(tmp_path: Path) -> None:
    (tmp_path / "live6b-copy.jsonl").touch()
    with pytest.raises(LedgerError, match="file name"):
        pending_ledgers(tmp_path)


# --- cleanup --------------------------------------------------------------------------


class Store:
    """Users and tickets for cleanup; ``broken`` IDs fail, ``late`` ones appear later."""

    def __init__(self, records: dict[str, dict[str, Any]]) -> None:
        self.records = records
        self.broken: set[str] = set()
        self.ignored: set[str] = set()
        self.late: dict[str, dict[str, Any]] = {}
        self.asked: list[str] = []
        self.closed = False

    def exists(self, uid: str) -> bool:
        return self.read(uid) is not None

    def read(self, record_id: str) -> tuple[dict[str, Any], Any] | None:
        self.asked.append(record_id)
        if record_id in self.broken:
            raise RuntimeError("an answer that could quote a token")
        found = self.records.get(record_id)
        return None if found is None else (found, "version")

    def delete(self, record_id: str, version: str = "version") -> None:
        assert version == "version"
        if record_id not in self.ignored:
            del self.records[record_id]

    def close(self) -> None:
        self.closed = True

    def settle(self, _seconds: float) -> None:
        self.records |= self.late
        self.late = {}


def never_sleep(_seconds: float) -> None:
    pytest.fail("waited although every record was confirmed")


def planned(folder: Path, *, created: bool = True) -> tuple[Ledger, str, str]:
    ledger = Ledger.create(folder)
    first, second = ledger.uid("first"), ledger.uid("second")
    for uid in (first, second):
        ledger.plan("user", uid)
        if created:
            ledger.created("user", uid)
    return ledger, first, second


def test_cleanup_deletes_only_what_the_ledger_names(tmp_path: Path) -> None:
    ledger, first, second = planned(tmp_path)
    ledger.plan("document", DOC)
    ledger.created("document", DOC)
    users = Store({first: {}, second: {}, "live6b-other": {}})
    tickets = Store({DOC: {"uid": ledger.uid("x")}, "other": {"uid": "x"}})
    assert clean_records(ledger, lambda: users, lambda: tickets, never_sleep) == []
    assert users.records == {"live6b-other": {}}
    assert tickets.records == {"other": {"uid": "x"}}
    assert set(users.asked) == {first, second}
    assert users.closed
    assert tickets.closed
    assert Ledger.load(ledger.path).is_clean


def test_one_failure_leaves_only_that_record_pending(tmp_path: Path) -> None:
    ledger, first, second = planned(tmp_path)
    users = Store({first: {}, second: {}})
    users.broken = {first}
    problems = clean_records(ledger, lambda: users, lambda: Store({}), never_sleep)
    assert problems == [f"users/{first}: RuntimeError"]  # the type only, never the text
    assert Ledger.load(ledger.path).pending("user") == (first,)
    users.broken = set()
    again = Ledger.load(ledger.path)
    assert clean_records(again, lambda: users, lambda: Store({}), never_sleep) == []
    assert users.records == {}


def test_no_connection_leaves_everything_pending(tmp_path: Path) -> None:
    ledger, first, second = planned(tmp_path)
    ledger.plan("document", DOC)
    ledger.created("document", DOC)
    tickets = Store({DOC: {"uid": ledger.uid("x")}})

    def unreachable() -> Store:
        raise ConnectionError("quotes a request")

    problems = clean_records(ledger, unreachable, lambda: tickets, never_sleep)
    assert problems == [f"users/{uid}: ConnectionError" for uid in (first, second)]
    assert tickets.records == {}  # the other kind is still cleaned
    assert ledger.pending("document") == ()


def test_deletion_without_effect_is_not_reported_as_clean(tmp_path: Path) -> None:
    ledger, first, second = planned(tmp_path)
    users = Store({first: {}, second: {}})
    users.ignored = {second}
    (problem,) = clean_records(ledger, lambda: users, lambda: Store({}), never_sleep)
    assert problem == f"users/{second}: still there after deletion"
    assert ledger.pending("user") == (second,)


def test_record_created_late_by_a_timed_out_request_is_found(tmp_path: Path) -> None:
    ledger, first, second = planned(tmp_path, created=False)
    users = Store({})
    users.late = {first: {}}
    assert clean_records(ledger, lambda: users, lambda: Store({}), users.settle) == []
    assert users.records == {}  # ``first`` appeared during the wait and was deleted
    assert ledger.is_clean
    assert users.asked.count(second) == 2


def test_ticket_of_someone_else_is_never_deleted(tmp_path: Path) -> None:
    ledger = Ledger.create(tmp_path)
    ledger.plan("document", DOC)
    ledger.created("document", DOC)
    tickets = Store({DOC: {"uid": "a-real-user"}})
    (problem,) = clean_records(ledger, lambda: Store({}), lambda: tickets, never_sleep)
    assert "belongs to someone else" in problem
    assert tickets.records == {DOC: {"uid": "a-real-user"}}
    assert not ledger.is_clean


def test_cleanup_scope_cannot_create_or_change_anything(tmp_path: Path) -> None:
    ledger, first, second = planned(tmp_path)
    ledger.clean("user", first)
    scope = cleanup_scope(ledger)
    for call in Call:
        if call not in {Call.TOKEN, Call.LOOKUP, Call.DELETE}:
            with pytest.raises(BlockedError):
                scope.spend(call)
    with pytest.raises(BlockedError, match="outside this run"):
        scope.check_user(first)  # already clean, so no longer allowed
    scope.check_user(second)


# --- a run needs its opt-in -----------------------------------------------------------


def test_run_is_refused_without_a_ledger_folder() -> None:
    with pytest.raises(LiveSuiteRefusedError):
        LiveRun(config(), LiveGuards())


def test_missing_api_key_is_refused_before_anything_is_recorded(tmp_path: Path) -> None:
    run = LiveRun(replace(config(), ledger_dir=tmp_path), LiveGuards())
    with pytest.raises(LiveSuiteRefusedError, match=_gate.WEB_API_KEY):
        run.sign_in("core")
    assert run.ledger.is_clean
    assert run.close() == []
