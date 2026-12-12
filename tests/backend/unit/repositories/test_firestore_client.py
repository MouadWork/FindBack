"""Client construction refuses unsafe setups; document IDs are validated."""

from collections.abc import Callable
from typing import Any

import pytest
from google.api_core.exceptions import Aborted, AlreadyExists, DeadlineExceeded, PermissionDenied
from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore

from findback_backend.policies.decision import DenyReason
from findback_backend.repositories import firestore_client as fc
from findback_backend.repositories.firestore_client import (
    AUTO_ID_LENGTH,
    MAX_DOCUMENT_ID_BYTES,
    FirestoreConfigError,
    build_client,
    is_valid_document_id,
    new_document_id,
)
from findback_backend.services.claims import chat_exists_error, claim_exists_error
from findback_backend.settings import FIRESTORE_EMULATOR_VAR, Environment, Settings
from tests._factories import settings_for


class _Recorder:
    """Stands in for ``firestore.Client`` so no connection is ever attempted."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self


def _with(settings: Settings, **changes: Any) -> Settings:
    # model_construct skips validation, so settings that the Settings class itself
    # would refuse can still reach build_client (defence in depth).
    return Settings.model_construct(**{**settings.model_dump(), **changes})


@pytest.mark.parametrize("env", [Environment.DEV, Environment.TEST])
@pytest.mark.usefixtures("emulator_env")
def test_emulator_profile_builds_anonymous_client(env: Environment) -> None:
    factory = _Recorder()
    settings = settings_for(env)
    client: object = build_client(settings, factory=factory)
    assert client is factory
    (call,) = factory.calls
    assert call["project"] == settings.firebase_project_id
    assert isinstance(call["credentials"], AnonymousCredentials)


@pytest.mark.usefixtures("emulator_env")
def test_emulator_profile_needs_matching_environment_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _Recorder()
    settings = settings_for(Environment.TEST)
    monkeypatch.delenv(FIRESTORE_EMULATOR_VAR)
    with pytest.raises(FirestoreConfigError):
        build_client(settings, factory=factory)
    monkeypatch.setenv(FIRESTORE_EMULATOR_VAR, "127.0.0.1:9999")
    with pytest.raises(FirestoreConfigError):
        build_client(settings, factory=factory)
    assert factory.calls == []


@pytest.mark.parametrize("host", ["10.0.0.5:8080", "firestore.googleapis.com:443"])
@pytest.mark.usefixtures("emulator_env")
def test_emulator_must_be_loopback(monkeypatch: pytest.MonkeyPatch, host: str) -> None:
    factory = _Recorder()
    settings = _with(settings_for(Environment.TEST), firestore_emulator_host=host)
    monkeypatch.setenv(FIRESTORE_EMULATOR_VAR, host)
    with pytest.raises(FirestoreConfigError, match="loopback"):
        build_client(settings, factory=factory)
    assert factory.calls == []


@pytest.mark.usefixtures("emulator_env")
def test_emulator_profile_refuses_real_project() -> None:
    factory = _Recorder()
    settings = _with(settings_for(Environment.TEST), firebase_project_id="findback-campus-prod")
    with pytest.raises(FirestoreConfigError, match="demo-"):
        build_client(settings, factory=factory)
    assert factory.calls == []


def test_prod_builds_default_client() -> None:
    factory = _Recorder()
    settings = settings_for(Environment.PROD)
    build_client(settings, factory=factory)
    assert factory.calls == [{"project": settings.firebase_project_id}]


def test_prod_refuses_emulator_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = _Recorder()
    settings = settings_for(Environment.PROD)
    monkeypatch.setenv(FIRESTORE_EMULATOR_VAR, "127.0.0.1:8080")
    with pytest.raises(FirestoreConfigError):
        build_client(settings, factory=factory)
    assert factory.calls == []


@pytest.mark.parametrize("value", ["found1", "found1_user_claimant", "a" * MAX_DOCUMENT_ID_BYTES])
def test_valid_document_ids(value: str) -> None:
    assert is_valid_document_id(value)


@pytest.mark.parametrize(
    "value",
    ["", "a/b", "/", ".", "..", "__name__", "__x__", "a" * (MAX_DOCUMENT_ID_BYTES + 1)],
)
def test_invalid_document_ids(value: str) -> None:
    assert not is_valid_document_id(value)


def test_new_document_ids_are_random_and_valid() -> None:
    ids = {new_document_id() for _ in range(200)}
    assert len(ids) == 200
    assert all(len(i) == AUTO_ID_LENGTH and i.isalnum() and i.isascii() for i in ids)
    assert all(is_valid_document_id(i) for i in ids)


class _FakeClient:
    def __init__(self) -> None:
        self.read_only: list[bool] = []

    def transaction(self, *, read_only: bool = False) -> object:
        self.read_only.append(read_only)
        return object()


def _sdk_raising(*errors: BaseException) -> Callable[..., Any]:
    """Stands in for ``firestore.transactional``: each call raises the next error."""
    queue = list(errors)

    def transactional(func: Callable[..., Any]) -> Callable[..., Any]:
        def run(transaction: object) -> Any:
            if queue:
                raise queue.pop(0)
            return func(transaction)

        return run

    return transactional


def _already_exists() -> AlreadyExists:
    return AlreadyExists("x")  # type: ignore[no-untyped-call]  # untyped in google-api-core


def _exhausted() -> ValueError:
    try:
        aborted = Aborted("busy")  # type: ignore[no-untyped-call]  # untyped in google-api-core
        raise ValueError("Failed to commit transaction in 5 attempts.") from aborted
    except ValueError as error:
        return error


def test_run_transaction_reruns_once_after_already_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(firestore, "transactional", _sdk_raising(_already_exists()))
    assert fc.run_transaction(_FakeClient(), lambda _tx: "done") == "done"  # type: ignore[arg-type]


@pytest.mark.parametrize("read_only", [False, True])
def test_run_transaction_passes_the_read_only_flag(
    monkeypatch: pytest.MonkeyPatch, read_only: bool
) -> None:
    monkeypatch.setattr(firestore, "transactional", _sdk_raising())
    client = _FakeClient()
    run = fc.run_transaction
    assert run(client, lambda _tx: "done", read_only=read_only) == "done"  # type: ignore[arg-type]
    assert client.read_only == [read_only]


def _fails_twice_with_already_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    twice = _sdk_raising(_already_exists(), _already_exists())
    monkeypatch.setattr(firestore, "transactional", twice)


def test_run_transaction_raises_callers_error_when_create_keeps_failing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fails_twice_with_already_exists(monkeypatch)
    with pytest.raises(LookupError, match="claim exists"):
        fc.run_transaction(
            _FakeClient(),  # type: ignore[arg-type]
            lambda _tx: "done",
            on_already_exists=lambda: LookupError("claim exists"),
        )
    _fails_twice_with_already_exists(monkeypatch)
    with pytest.raises(fc.DocumentExistsError):
        fc.run_transaction(_FakeClient(), lambda _tx: "done")  # type: ignore[arg-type]


def _frames(error: BaseException) -> int:
    count, tb = 0, error.__traceback__
    while tb is not None:
        count, tb = count + 1, tb.tb_next
    return count


def test_every_request_gets_its_own_already_exists_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Audit M1: a shared instance would keep earlier requests' frames alive."""
    raised: list[BaseException] = []
    for _ in range(3):
        _fails_twice_with_already_exists(monkeypatch)
        with pytest.raises(LookupError) as info:
            fc.run_transaction(
                _FakeClient(),  # type: ignore[arg-type]
                lambda _tx: "done",
                on_already_exists=lambda: LookupError("exists"),
            )
        raised.append(info.value)
    assert len({id(e) for e in raised}) == 3
    assert len({_frames(e) for e in raised}) == 1  # tracebacks don't grow request after request


def test_claim_service_error_factories_are_fresh() -> None:
    first, second = claim_exists_error(), claim_exists_error()
    assert first is not second
    assert first.reason is second.reason is DenyReason.CLAIM_EXISTS
    assert chat_exists_error() is not chat_exists_error()
    assert chat_exists_error().rule == "chats.create.create_only"


def test_run_transaction_reports_exhausted_retries_as_contention(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(firestore, "transactional", _sdk_raising(_exhausted()))
    with pytest.raises(fc.TransactionContentionError) as info:
        fc.run_transaction(_FakeClient(), lambda _tx: "done")  # type: ignore[arg-type]
    assert isinstance(info.value.__cause__, ValueError)


def test_run_transaction_reports_read_time_abort_as_contention(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Audit M2: the SDK does not retry an Aborted raised by a read inside the work."""
    aborted = Aborted("lock timeout")  # type: ignore[no-untyped-call]  # untyped in google-api-core
    monkeypatch.setattr(firestore, "transactional", _sdk_raising(aborted))
    with pytest.raises(fc.TransactionContentionError) as info:
        fc.run_transaction(_FakeClient(), lambda _tx: "done")  # type: ignore[arg-type]
    assert info.value.__cause__ is aborted


@pytest.mark.parametrize(
    "error",
    [
        ValueError("bad"),
        RuntimeError("boom"),
        PermissionDenied("no"),  # type: ignore[no-untyped-call]  # untyped in google-api-core
        DeadlineExceeded("slow"),  # type: ignore[no-untyped-call]  # untyped in google-api-core
    ],
    ids=["value", "runtime", "permission", "deadline"],
)
def test_run_transaction_never_calls_other_errors_contention(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    monkeypatch.setattr(firestore, "transactional", _sdk_raising(error))
    with pytest.raises(type(error)) as info:
        fc.run_transaction(_FakeClient(), lambda _tx: "done")  # type: ignore[arg-type]
    assert info.value is error


def test_value_error_with_other_cause_is_not_contention(monkeypatch: pytest.MonkeyPatch) -> None:
    try:
        raise ValueError("wrapped") from KeyError("x")
    except ValueError as caught:
        error = caught
    monkeypatch.setattr(firestore, "transactional", _sdk_raising(error))
    with pytest.raises(ValueError, match="wrapped"):
        fc.run_transaction(_FakeClient(), lambda _tx: "done")  # type: ignore[arg-type]
