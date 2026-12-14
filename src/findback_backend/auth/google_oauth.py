"""Google sign-in, steps 2 and 3 of architecture section 5.1 (OAuth 2.0 code flow).

* Start: a random ``state``, ``nonce`` and PKCE verifier (RFC 7636, ``S256``) are sealed
  in a short-lived signed token (``TokenSigner``, purpose ``OAUTH_STATE``) that travels
  in the ``findback_oauth`` cookie, and the browser is sent to Google.
* Callback: the cookie is opened, ``state`` is compared in constant time, the code is
  exchanged with the PKCE verifier, and the Google ID token's signature, audience,
  issuer and expiry are checked, then its ``nonce`` (in constant time) and ``sub``.

Outcomes are kept apart, as in ``auth.sessions``: ``GoogleSignInRejectedError`` (the
sign-in is refused; the browser is sent to ``?signin=failed``) and
``AuthUnavailableError`` (Google could not answer; 503, P6-9). No exception message
holds a code, a token, the client secret or Google's own error text.

Only prod has a real client (``HttpGoogleOAuthClient``); tests inject a fake (P6-12)
and dev has none, so its sign-in start answers ``503 oauth_unavailable`` (D7-6).
"""

import base64
import hashlib
import hmac
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx
from cryptography import x509
from google.auth import jwt as google_jwt
from google.auth.exceptions import GoogleAuthError

from findback_backend.auth.cookies import OAUTH_COOKIE_MAX_AGE_SECONDS
from findback_backend.auth.sessions import AuthUnavailableError, is_jwt_shaped
from findback_backend.security.tokens import InvalidTokenError, TokenPurpose, TokenSigner
from findback_backend.settings import Settings

AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"  # noqa: S105 (a URL, not a secret)
CERTS_URL = "https://www.googleapis.com/oauth2/v1/certs"
GOOGLE_ISSUERS = frozenset({"accounts.google.com", "https://accounts.google.com"})
SCOPES = "openid email profile"  # D7-7
PROMPT = "select_account"  # D7-7
# The callback's full path. The router test checks it matches the mounted route.
CALLBACK_PATH = "/api/v1/auth/google/callback"
GOOGLE_HTTP_TIMEOUT_SECONDS = 10.0  # P6-13
CLOCK_SKEW_SECONDS = 60  # D7-2, for the Google ID token's iat and exp
OAUTH_STATE_TTL_SECONDS = OAUTH_COOKIE_MAX_AGE_SECONDS  # the cookie and the token agree
RANDOM_BYTES = 32
MAX_CALLBACK_VALUE_CHARS = 2048  # state, code: anything longer is refused unread

# secrets.token_urlsafe(32): 43 URL-safe characters (also a valid PKCE verifier length).
_RANDOM_VALUE = re.compile(r"[A-Za-z0-9_-]{43}")
_SEALED_FIELDS = frozenset({"state", "nonce", "verifier"})


class GoogleSignInRejectedError(Exception):
    """Google sign-in was refused. The message is a fixed label, safe to log."""


@dataclass(frozen=True)
class OAuthStart:
    """The per-sign-in secrets created at start and checked at the callback."""

    state: str
    nonce: str
    code_verifier: str

    @property
    def code_challenge(self) -> str:
        return pkce_challenge(self.code_verifier)


def pkce_challenge(code_verifier: str) -> str:
    """RFC 7636 ``S256``: base64url(sha256(verifier)) without padding."""
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def new_oauth_start() -> OAuthStart:
    return OAuthStart(
        state=secrets.token_urlsafe(RANDOM_BYTES),
        nonce=secrets.token_urlsafe(RANDOM_BYTES),
        code_verifier=secrets.token_urlsafe(RANDOM_BYTES),
    )


def seal_oauth_start(signer: TokenSigner, start: OAuthStart) -> str:
    """The signed cookie value. Signed, not encrypted (section 5.1 step 2)."""
    data = {"state": start.state, "nonce": start.nonce, "verifier": start.code_verifier}
    return signer.sign(TokenPurpose.OAUTH_STATE, OAUTH_STATE_TTL_SECONDS, data)


def open_oauth_start(signer: TokenSigner, sealed: str | None) -> OAuthStart:
    """Check the cookie's signature, purpose and expiry, then its contents."""
    if sealed is None:
        raise GoogleSignInRejectedError("no state cookie")
    try:
        verified = signer.verify(sealed, TokenPurpose.OAUTH_STATE)
    except InvalidTokenError as exc:
        raise GoogleSignInRejectedError(f"state cookie {exc.reason}") from None
    data = verified.data
    if set(data) != _SEALED_FIELDS or not all(
        isinstance(value, str) and _RANDOM_VALUE.fullmatch(value) for value in data.values()
    ):
        raise GoogleSignInRejectedError("state cookie contents")
    return OAuthStart(state=data["state"], nonce=data["nonce"], code_verifier=data["verifier"])


def same_secret(expected: str, received: object) -> bool:
    """Constant-time comparison for ``state`` and ``nonce`` (any input type is safe)."""
    if not isinstance(received, str) or not received.isascii():
        return False
    if len(received) > MAX_CALLBACK_VALUE_CHARS:
        return False
    return hmac.compare_digest(expected.encode("ascii"), received.encode("ascii"))


class GoogleOAuthClient(Protocol):
    """Google's side of the code flow. Prod: ``HttpGoogleOAuthClient``; tests: a fake."""

    def authorization_url(self, *, state: str, nonce: str, code_challenge: str) -> str: ...

    def exchange_code(self, code: str, code_verifier: str) -> str:
        """Return the Google ID token for ``code``."""
        ...

    def verify_id_token(self, id_token: str) -> Mapping[str, Any]:
        """Check signature, audience, issuer and expiry; return the claims."""
        ...


def google_id_token_for(client: GoogleOAuthClient, start: OAuthStart, code: str) -> str:
    """Exchange ``code`` and return the verified Google ID token for ``signInWithIdp``.

    ``nonce`` and ``sub`` are checked here, outside the client, so no client can skip
    them.
    """
    id_token = client.exchange_code(code, start.code_verifier)
    claims = client.verify_id_token(id_token)
    if not same_secret(start.nonce, claims.get("nonce")):
        raise GoogleSignInRejectedError("nonce mismatch")
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise GoogleSignInRejectedError("no subject")
    return id_token


class HttpGoogleOAuthClient:
    """The real Google endpoints, over httpx with explicit timeouts (P6-13).

    Google's signing certificates are fetched on every verification (no cache, D7-2)
    and the token is checked with google-auth's ``jwt.decode``, the function
    ``id_token.verify_oauth2_token`` itself uses. The certificates are fetched here
    rather than by google-auth so that the timeout is ours (google-auth's default is
    120 s) and a broken certificate answer counts as an outage, not a bad token.
    """

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        *,
        timeout_seconds: float = GOOGLE_HTTP_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not client_id or not client_secret:
            raise ValueError("the Google OAuth client ID and secret are required")
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._timeout = timeout_seconds
        self._transport = transport

    @classmethod
    def from_settings(cls, settings: Settings) -> "HttpGoogleOAuthClient | None":
        """The prod client, or ``None`` where no OAuth client is configured (dev/test)."""
        secret = settings.google_oauth_client_secret
        if not settings.google_oauth_client_id or secret is None:
            return None
        return cls(
            settings.google_oauth_client_id,
            secret.get_secret_value(),
            settings.effective_backend_public_url + CALLBACK_PATH,
        )

    def _http(self) -> httpx.Client:
        return httpx.Client(
            timeout=self._timeout, transport=self._transport, follow_redirects=False
        )

    def authorization_url(self, *, state: str, nonce: str, code_challenge: str) -> str:
        query = {
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "response_type": "code",
            "scope": SCOPES,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "prompt": PROMPT,
        }
        return f"{AUTHORIZATION_ENDPOINT}?{urlencode(query)}"

    def exchange_code(self, code: str, code_verifier: str) -> str:
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": code_verifier,
            "client_id": self._client_id,
            "client_secret": self._client_secret,  # in the body, never in the URL
            "redirect_uri": self._redirect_uri,
        }
        try:
            with self._http() as http:
                response = http.post(
                    TOKEN_ENDPOINT, data=form, headers={"Accept": "application/json"}
                )
        except httpx.HTTPError as exc:
            raise AuthUnavailableError(f"google token endpoint: {type(exc).__name__}") from None
        if response.status_code in {400, 401}:  # invalid_grant, invalid_client, ...
            raise GoogleSignInRejectedError("code exchange refused")
        if response.status_code != 200:
            raise AuthUnavailableError(f"google token endpoint answered {response.status_code}")
        try:
            answer = response.json()
        except ValueError:
            answer = None
        id_token = answer.get("id_token") if isinstance(answer, dict) else None
        if not isinstance(id_token, str) or not is_jwt_shaped(id_token):
            raise AuthUnavailableError("google token endpoint: unexpected answer")
        return id_token

    def _certificates(self) -> dict[str, str]:
        try:
            with self._http() as http:
                response = http.get(CERTS_URL, headers={"Accept": "application/json"})
        except httpx.HTTPError as exc:
            raise AuthUnavailableError(f"google certificates: {type(exc).__name__}") from None
        if response.status_code != 200:
            raise AuthUnavailableError(f"google certificates answered {response.status_code}")
        try:
            certs = response.json()
        except ValueError:
            certs = None
        if not isinstance(certs, dict) or not certs:
            raise AuthUnavailableError("google certificates: unexpected answer")
        for key_id, pem in certs.items():
            if not isinstance(key_id, str) or not isinstance(pem, str):
                raise AuthUnavailableError("google certificates: unexpected answer")
            try:
                x509.load_pem_x509_certificate(pem.encode("ascii"))
            except (ValueError, UnicodeEncodeError):
                raise AuthUnavailableError("google certificates: unreadable") from None
        return certs

    def verify_id_token(self, id_token: str) -> Mapping[str, Any]:
        certs = self._certificates()
        try:
            # google-auth ships no annotations for jwt.decode; the result is checked below.
            claims = google_jwt.decode(  # type: ignore[no-untyped-call]
                id_token,
                certs=certs,
                audience=self._client_id,
                clock_skew_in_seconds=CLOCK_SKEW_SECONDS,
            )
        except (ValueError, TypeError, GoogleAuthError):
            raise GoogleSignInRejectedError("google id token refused") from None
        if not isinstance(claims, Mapping) or claims.get("iss") not in GOOGLE_ISSUERS:
            raise GoogleSignInRejectedError("google id token issuer")
        return claims
