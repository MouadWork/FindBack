"""Identity Toolkit ``accounts:signInWithIdp`` over REST (architecture section 5.1 step 4).

A Google ID token becomes a Firebase ID token. The call goes to the Auth emulator
(loopback, from settings) in dev/test and to Google in prod; the Web API key travels
in the ``X-Goog-Api-Key`` header, never in the URL, so it cannot end up in an access
log. Every request has an explicit timeout (P6-13).

Answers are classified like the Admin SDK's: Firebase refusing the identity (HTTP 400,
for example a disabled user) is ``SessionRejectedError``; anything that is not an
answer about the user (timeouts, connection errors, 401/403 from a bad key, 429, 5xx,
an unreadable body) is ``AuthUnavailableError``. No Firebase error text is passed on.
"""

import logging
from urllib.parse import urlencode

import httpx

from findback_backend.auth.sessions import (
    AuthUnavailableError,
    SessionRejectedError,
    is_jwt_shaped,
)
from findback_backend.settings import Settings

logger = logging.getLogger("findback.auth")

PRODUCTION_BASE_URL = "https://identitytoolkit.googleapis.com/v1"
SIGN_IN_TIMEOUT_SECONDS = 10.0
GOOGLE_PROVIDER_ID = "google.com"
API_KEY_HEADER = "X-Goog-Api-Key"


class FirebaseIdentity:
    """``GoogleSignIn`` for ``auth.sessions.SessionIssuer``."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        request_uri: str,
        *,
        timeout_seconds: float = SIGN_IN_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("a Firebase Web API key is required")
        self._url = f"{base_url.rstrip('/')}/accounts:signInWithIdp"
        self._api_key = api_key
        self._request_uri = request_uri
        self._timeout = httpx.Timeout(timeout_seconds)
        self._transport = transport

    @classmethod
    def from_settings(cls, settings: Settings) -> "FirebaseIdentity":
        if settings.uses_emulators:
            # Validated by Settings: a loopback host:port that matches the process env.
            host = settings.firebase_auth_emulator_host
            base_url = f"http://{host}/identitytoolkit.googleapis.com/v1"
        else:
            base_url = PRODUCTION_BASE_URL
        return cls(
            base_url,
            settings.effective_firebase_web_api_key,
            settings.effective_backend_public_url,
        )

    def sign_in_with_google(self, google_id_token: str) -> str:
        body = {
            "postBody": urlencode({"id_token": google_id_token, "providerId": GOOGLE_PROVIDER_ID}),
            "requestUri": self._request_uri,
            "returnSecureToken": True,
            "returnIdpCredential": False,
        }
        try:
            with httpx.Client(
                timeout=self._timeout, follow_redirects=False, transport=self._transport
            ) as client:
                response = client.post(
                    self._url, json=body, headers={API_KEY_HEADER: self._api_key}
                )
        except httpx.HTTPError as exc:
            logger.warning("signInWithIdp unreachable: %s", type(exc).__name__)
            raise AuthUnavailableError("signInWithIdp unreachable") from None
        if response.status_code == httpx.codes.BAD_REQUEST:
            logger.info("signInWithIdp refused the identity")
            raise SessionRejectedError("signInWithIdp refused the identity")
        if response.status_code != httpx.codes.OK:
            logger.warning("signInWithIdp failed with HTTP %s", response.status_code)
            raise AuthUnavailableError("signInWithIdp failed")
        try:
            id_token = response.json().get("idToken")
        except (ValueError, AttributeError):
            id_token = None
        if not isinstance(id_token, str) or not is_jwt_shaped(id_token):
            logger.warning("signInWithIdp gave an unexpected answer")
            raise AuthUnavailableError("signInWithIdp gave an unexpected answer")
        return id_token
