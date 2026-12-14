# ruff: noqa: S101 (assert is how pytest tests are written; see pyproject.toml for tests/)
"""L1: the production clients start with the real key, and only without emulators.

Read-only: one lookup of a user that doesn't exist and the app's own readiness query.
Nothing is sent twice; a failed request ends the check.
Needs ``FINDBACK_LIVE_ALLOW_READS=1``.
"""

import secrets

import pytest
from pydantic import ValidationError
from tests_live._cleanup import LiveUsers
from tests_live._gate import VERIFICATION_PROJECT
from tests_live._guard import Call, LiveGuards, Scope
from tests_live._live_run import live_settings

from findback_backend.api.container import ServiceContainer
from findback_backend.auth.sessions import AuthUnavailableError, FirebaseAdminAuth
from findback_backend.repositories.firestore_client import FirestoreConfigError, build_client
from findback_backend.settings import AUTH_EMULATOR_VAR, FIRESTORE_EMULATOR_VAR

pytestmark = pytest.mark.usefixtures("reads_allowed")


@pytest.mark.parametrize("variable", [FIRESTORE_EMULATOR_VAR, AUTH_EMULATOR_VAR])
def test_l1_production_refuses_an_emulator_variable(
    monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    settings = live_settings()
    auth = FirebaseAdminAuth(VERIFICATION_PROJECT, uses_emulator=False)
    monkeypatch.setenv(variable, "127.0.0.1:1")
    with pytest.raises(ValidationError):
        live_settings()
    if variable == FIRESTORE_EMULATOR_VAR:
        with pytest.raises(FirestoreConfigError):
            build_client(settings)
    else:
        with pytest.raises(AuthUnavailableError):
            auth.verify_session_cookie("a.b.c")


def test_l1_real_clients_reach_firebase_and_firestore(guards: LiveGuards) -> None:
    uid = f"live6b-absent-{secrets.token_hex(6)}"
    scope = Scope(
        {Call.TOKEN: 2, Call.LOOKUP: 1, Call.READY_PROBE: 1},
        users=lambda: (uid,),
        retries=False,
    )
    users = LiveUsers()
    services = ServiceContainer(live_settings())
    try:
        with guards.allow(scope):
            assert not users.exists(uid)
            services.ping()
    finally:
        services.close()
        users.close()
