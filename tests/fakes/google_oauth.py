"""A fake Google OAuth server (P6-12): the ``GoogleOAuthClient`` protocol, offline.

It behaves like Google where it matters to the backend:

* ``authorization_url`` remembers each sign-in's ``nonce`` and PKCE challenge;
* ``approve`` plays the user consenting and returns a code for that sign-in;
* ``exchange_code`` accepts each code once, and only with the matching PKCE verifier;
* ``verify_id_token`` returns the claims of a token it issued (the real signature,
  audience, issuer and expiry checks are unit-tested with a test RSA key).

``token_for`` decides what the "Google ID token" string is. HTTP tests use the default
(an opaque JWT-shaped string); emulator tests pass a factory that builds the unsigned
token the Auth emulator's ``signInWithIdp`` accepts.
"""

import base64
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from findback_backend.auth.dev_identity import DEV_GOOGLE_CLIENT_ID, GOOGLE_ISSUER
from findback_backend.auth.google_oauth import GoogleSignInRejectedError, pkce_challenge

FAKE_AUTHORIZATION_URL = "https://accounts.google.test/o/oauth2/v2/auth"


@dataclass(frozen=True)
class Grant:
    """One consented sign-in: what Google would put in the ID token."""

    nonce: str
    challenge: str
    subject: str
    email: str
    name: str

    def claims(self) -> dict[str, Any]:
        return {
            "iss": "https://accounts.google.com",
            "sub": self.subject,
            "email": self.email,
            "email_verified": True,
            "name": self.name,
            "nonce": self.nonce,
        }


def _segment(value: Mapping[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()


def emulator_google_token(grant: Grant) -> str:
    """An unsigned Google ID token; only the Auth emulator's ``signInWithIdp`` accepts it."""
    now = int(time.time())
    claims = grant.claims() | {"aud": DEV_GOOGLE_CLIENT_ID, "iss": GOOGLE_ISSUER}
    claims |= {"iat": now, "exp": now + 300}
    return f"{_segment({'alg': 'none', 'typ': 'JWT'})}.{_segment(claims)}."


def opaque_token(grant: Grant) -> str:
    body = base64.urlsafe_b64encode(json.dumps(grant.claims()).encode()).rstrip(b"=").decode()
    return f"fake-google.{body}.sig"


class FakeGoogleOAuth:
    def __init__(self, token_for: Callable[[Grant], str] = opaque_token) -> None:
        self.token_for = token_for
        self.started: dict[str, tuple[str, str]] = {}  # state -> (nonce, challenge)
        self._grants: dict[str, Grant] = {}
        self._claims: dict[str, dict[str, Any]] = {}
        self.exchanges: list[tuple[str, str]] = []
        self.exchange_failure: Exception | None = None
        self.verify_failure: Exception | None = None
        self.claims_override: dict[str, Any] = {}

    def authorization_url(self, *, state: str, nonce: str, code_challenge: str) -> str:
        self.started[state] = (nonce, code_challenge)
        query = {"state": state, "nonce": nonce, "code_challenge": code_challenge}
        return f"{FAKE_AUTHORIZATION_URL}?{urlencode(query)}"

    def approve(
        self,
        location: str,
        *,
        subject: str = "google-sub-1",
        email: str = "amine@example.edu",
        name: str = "Amine",
    ) -> tuple[str, str]:
        """The user consents on Google's page. Returns ``(state, code)`` for the callback."""
        query = parse_qs(urlsplit(location).query)
        state = query["state"][0]
        nonce, challenge = self.started[state]
        code = f"code-{len(self._grants) + len(self.exchanges) + 1}"
        self._grants[code] = Grant(nonce, challenge, subject, email, name)
        return state, code

    def exchange_code(self, code: str, code_verifier: str) -> str:
        self.exchanges.append((code, code_verifier))
        if self.exchange_failure is not None:
            raise self.exchange_failure
        grant = self._grants.pop(code, None)  # a code works once
        if grant is None or pkce_challenge(code_verifier) != grant.challenge:
            raise GoogleSignInRejectedError("code exchange refused")
        token = self.token_for(grant)
        merged = grant.claims() | self.claims_override  # a None override removes a claim
        self._claims[token] = {name: v for name, v in merged.items() if v is not None}
        return token

    def verify_id_token(self, id_token: str) -> Mapping[str, Any]:
        if self.verify_failure is not None:
            raise self.verify_failure
        claims = self._claims.get(id_token)
        if claims is None:
            raise GoogleSignInRejectedError("google id token refused")
        return claims
