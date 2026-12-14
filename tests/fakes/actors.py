"""Test-only sign-in: a verifier that accepts fixed tokens for known actors.

It exists only under ``tests/``; the app's default is the Firebase session verifier.
Tokens look like ``test-id-token:<uid>`` and are accepted only for the actors a
test registers, so a test can pose as several users (architecture section 5.2).
"""

from collections.abc import Iterable

from findback_backend.domain.actor import Actor

TOKEN_PREFIX = "test-id-token:"  # noqa: S105 (a test-only marker, not a secret)
CLIENT_HEADERS = {"X-FindBack-Client": "streamlit"}


def token_for(actor: Actor) -> str:
    return TOKEN_PREFIX + actor.uid


class FakeVerifier:
    def __init__(self, actors: Iterable[Actor]) -> None:
        self._by_token = {token_for(actor): actor for actor in actors}
        self.calls = 0

    def verify(self, token: str) -> Actor | None:
        self.calls += 1
        return self._by_token.get(token)


def auth_headers(actor: Actor, idempotency_key: str | None = None) -> dict[str, str]:
    """Headers the Streamlit client sends: bearer token, client header, optional key."""
    headers = {"Authorization": f"Bearer {token_for(actor)}", **CLIENT_HEADERS}
    if idempotency_key is not None:
        headers["Idempotency-Key"] = idempotency_key
    return headers
