"""One writing run of the live suite: its ledger, its connections and its cleanup."""

import secrets
import time
from collections import Counter
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource
from tests_live import _cleanup
from tests_live._cleanup import TIMEOUT_SECONDS, LiveTickets, LiveUsers, clean_ledger
from tests_live._gate import VERIFICATION_PROJECT, WEB_API_KEY, LiveConfig, LiveSuiteRefusedError
from tests_live._guard import Call, LiveGuards, Scope
from tests_live._ledger import Ledger

from findback_backend.auth.firebase_identity import API_KEY_HEADER, PRODUCTION_BASE_URL
from findback_backend.auth.sessions import FirebaseAdminAuth
from findback_backend.settings import Settings

FRONTEND = "https://app.findback-live.invalid"  # never contacted
BACKEND = "https://api.findback-live.invalid"  # never contacted
NOT_SENT = "unused-by-the-live-suite"


class _LiveSettings(Settings):
    """Only the values given here: no environment variable and no ``.env`` file."""

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],  # noqa: ARG003 (pydantic-settings signature)
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,  # noqa: ARG003
        dotenv_settings: PydanticBaseSettingsSource,  # noqa: ARG003
        file_secret_settings: PydanticBaseSettingsSource,  # noqa: ARG003
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (init_settings,)


def live_settings() -> Settings:
    """``prod`` settings fixed to the verification project.

    The signing key is random and lives in memory. ``prod`` also requires a Web API key
    and an OAuth client; these checks never send them, so placeholders are enough.
    """
    return _LiveSettings.model_validate(
        {
            "env": "prod",
            "firebase_project_id": VERIFICATION_PROJECT,
            "frontend_origin": FRONTEND,
            "backend_public_url": BACKEND,
            "firebase_web_api_key": NOT_SENT,
            "token_signing_key": secrets.token_urlsafe(48),
            "google_oauth_client_id": NOT_SENT,
            "google_oauth_client_secret": NOT_SENT,
        }
    )


@dataclass(frozen=True, repr=False)
class SignedIn:
    uid: str
    id_token: str


class LiveRun:
    def __init__(self, config: LiveConfig, guards: LiveGuards) -> None:
        if config.ledger_dir is None:
            raise LiveSuiteRefusedError("live suite refused: writing is not allowed")
        self._config = config
        self._guards = guards
        self.ledger = Ledger.create(config.ledger_dir)
        self.calls: Counter[Call] = Counter()
        self.auth = FirebaseAdminAuth(VERIFICATION_PROJECT, uses_emulator=False)
        self._users: LiveUsers | None = None
        self._tickets: LiveTickets | None = None

    @property
    def users(self) -> LiveUsers:
        self._users = self._users or LiveUsers()
        return self._users

    @property
    def tickets(self) -> LiveTickets:
        self._tickets = self._tickets or LiveTickets()
        return self._tickets

    @contextmanager
    def allow(self, limits: Mapping[Call, int], *, retries: bool = True) -> Iterator[Scope]:
        scope = Scope(
            limits,
            users=lambda: self.ledger.ids("user"),
            documents=lambda: self.ledger.ids("document"),
            uid_prefix=self.ledger.uid_prefix,
            retries=retries,
        )
        try:
            with self._guards.allow(scope):
                yield scope
        finally:
            self.calls += scope.used

    def sign_in(self, scenario: str) -> SignedIn:
        """Create one user by signing in with a custom token. Uses one lookup, one
        sign-in and, the first time, one service-account token."""
        if self._config.web_api_key is None:
            raise LiveSuiteRefusedError(f"live suite refused: {WEB_API_KEY} is missing")
        uid = self.ledger.uid(scenario)
        self.ledger.plan("user", uid)  # first: the guard refuses a user not recorded
        try:
            if self.users.exists(uid):
                raise LiveSuiteRefusedError("live suite refused: the new user already exists")
            body = {"token": self.users.custom_token(uid), "returnSecureToken": True}
        except Exception:
            # Sign-in wasn't sent, so this run created nothing and has nothing to delete.
            self.ledger.clean("user", uid)
            raise
        headers = {API_KEY_HEADER: self._config.web_api_key.get_secret_value()}
        with httpx.Client(timeout=TIMEOUT_SECONDS, trust_env=False) as client:
            answer = client.post(
                f"{PRODUCTION_BASE_URL}/accounts:signInWithCustomToken", json=body, headers=headers
            )
        answer.raise_for_status()
        self.ledger.created("user", uid)
        return SignedIn(uid, answer.json()["idToken"])

    def close(self) -> list[str]:
        """Close the connections, then clean up over new ones."""
        self.auth.close()
        for connection in (self._users, self._tickets):
            if connection is not None:
                connection.close()
        if self.ledger.is_clean:
            return []
        problems, scope = clean_ledger(self.ledger, self._guards)
        self.calls += scope.used
        return problems


@contextmanager
def late_writes_settled() -> Iterator[None]:
    """After a failure, wait before cleanup: a late write could bring a record back."""
    try:
        yield
    except Exception:
        time.sleep(_cleanup.SETTLE_SECONDS)
        raise


def wait_past(second: int, limit_seconds: float = 10.0) -> None:
    """Until the local clock is past ``second``: revocation has one-second resolution and
    Firebase's token times come from Google's clock, not this one."""
    deadline = time.monotonic() + limit_seconds
    while int(time.time()) <= second:
        if time.monotonic() > deadline:
            raise TimeoutError("the local clock is far behind Google's")
        time.sleep(0.05)


def issued_at(claims: Mapping[str, Any]) -> int:
    value = claims["iat"]
    if type(value) is not int:
        raise TypeError("iat is not a whole number")
    return value
