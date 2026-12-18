"""A fake Firebase for HTTP sign-in tests: ``FirebaseAuth`` and ``GoogleSignIn`` at once.

The real chain (emulator ``signInWithIdp``, firebase-admin) is covered by the
integration suites; this fake records what reached "Firebase" and can fail on demand.
"""

from collections.abc import Mapping
from typing import Any

START_MS = 1_800_000_000_000
NOW = START_MS // 1000
COOKIE = "issued.session.cookie"


class FakeFirebase:
    """Records the Google tokens it receives and the session cookies it creates."""

    def __init__(self, failure: Exception | None = None, *, auth_time: int = NOW) -> None:
        self.failure = failure
        self.auth_time = auth_time
        self.google_tokens: list[str] = []
        self.created: list[tuple[str, int]] = []
        self.revoked: list[str] = []
        self.revoke_failure: Exception | None = None
        self.deleted: list[str] = []
        self.delete_failure: Exception | None = None

    @property
    def uses_emulator(self) -> bool:
        return True

    def sign_in_with_google(self, google_id_token: str) -> str:
        self.google_tokens.append(google_id_token)
        if self.failure is not None:
            raise self.failure
        return "firebase.id.token"

    def verify_id_token(self, token: str) -> Mapping[str, Any]:
        del token
        return {
            "uid": "u1",
            "sub": "u1",
            "name": "Amine",
            "auth_time": self.auth_time,
            "iat": NOW,
            "exp": NOW + 3600,
        }

    def verify_session_cookie(self, cookie: str) -> Mapping[str, Any]:
        raise AssertionError(f"not used by sign-in: {cookie}")

    def create_session_cookie(self, id_token: str, expires_in_seconds: int) -> str:
        self.created.append((id_token, expires_in_seconds))
        return COOKIE

    def revoke_refresh_tokens(self, uid: str) -> None:
        self.revoked.append(uid)
        if self.revoke_failure is not None:
            raise self.revoke_failure

    def delete_user(self, uid: str) -> None:
        if self.delete_failure is not None:
            raise self.delete_failure
        self.deleted.append(uid)
