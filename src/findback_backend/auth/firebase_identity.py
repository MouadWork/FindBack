"""Identity Toolkit over REST (architecture section 5.1 step 4): Google and email accounts.

A Google ID token, or an email address and its password, becomes a Firebase ID token.
Passwords are sent to Firebase only, in the request body. Every call goes to the Auth emulator
(loopback, from settings) in dev/test and to Google in preview/prod; the Web API key travels
in the ``X-Goog-Api-Key`` header, never in the URL, so it cannot end up in an access
log. Every request has an explicit timeout (P6-13).

Answers are classified like the Admin SDK's: Firebase refusing the identity (HTTP 400,
for example a disabled user) is ``SessionRejectedError``; anything that is not an
answer about the user (timeouts, connection errors, 401/403 from a bad key, 429, 5xx,
an unreadable body) is ``AuthUnavailableError``. So is email sign-in that is not switched on
in the Firebase project. No Firebase error text is passed on.
"""

import logging
from typing import NoReturn
from urllib.parse import urlencode

import httpx

from findback_backend.auth.sessions import (
    AuthUnavailableError,
    SessionRejectedError,
    TooManyAttemptsError,
    is_jwt_shaped,
)
from findback_backend.settings import Settings

logger = logging.getLogger("findback.auth")

PRODUCTION_BASE_URL = "https://identitytoolkit.googleapis.com/v1"
SIGN_IN_TIMEOUT_SECONDS = 10.0
GOOGLE_PROVIDER_ID = "google.com"
API_KEY_HEADER = "X-Goog-Api-Key"
# Error codes of a 400 answer (the part before any " : ").
_TOO_MANY = frozenset({"TOO_MANY_ATTEMPTS_TRY_LATER", "RESET_PASSWORD_EXCEED_LIMIT"})
_NOT_SET_UP = frozenset(
    {"OPERATION_NOT_ALLOWED", "PASSWORD_LOGIN_DISABLED", "CONFIGURATION_NOT_FOUND", "API key not"}
)


class FirebaseIdentity:
    """``GoogleSignIn`` for ``SessionIssuer`` and the email accounts of ``auth_email``."""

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
        self._accounts = f"{base_url.rstrip('/')}/accounts:"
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
        return self._token(
            "signInWithIdp",
            {
                "postBody": urlencode(
                    {"id_token": google_id_token, "providerId": GOOGLE_PROVIDER_ID}
                ),
                "requestUri": self._request_uri,
                "returnSecureToken": True,
                "returnIdpCredential": False,
            },
        )

    def sign_in_with_password(self, email: str, password: str) -> str:
        return self._token(
            "signInWithPassword", {"email": email, "password": password, "returnSecureToken": True}
        )

    def register(self, email: str, password: str, display_name: str) -> str:
        """Create the account, then sign in, so that the ID token carries the name."""
        self._post(
            "signUp",
            {
                "email": email,
                "password": password,
                "displayName": display_name,
                "returnSecureToken": True,
            },
        )
        return self.sign_in_with_password(email, password)

    def send_verification(self, firebase_id_token: str) -> None:
        self._post("sendOobCode", {"requestType": "VERIFY_EMAIL", "idToken": firebase_id_token})

    def send_password_reset(self, email: str) -> None:
        self._post("sendOobCode", {"requestType": "PASSWORD_RESET", "email": email})

    def _token(self, method: str, body: dict[str, object]) -> str:
        response = self._post(method, body)
        try:
            id_token = response.json().get("idToken")
        except (ValueError, AttributeError):
            id_token = None
        if not isinstance(id_token, str) or not is_jwt_shaped(id_token):
            logger.warning("%s gave an unexpected answer", method)
            raise AuthUnavailableError(f"{method} gave an unexpected answer")
        return id_token

    def _post(self, method: str, body: dict[str, object]) -> httpx.Response:
        try:
            with httpx.Client(
                timeout=self._timeout, follow_redirects=False, transport=self._transport
            ) as client:
                response = client.post(
                    self._accounts + method, json=body, headers={API_KEY_HEADER: self._api_key}
                )
        except httpx.HTTPError as exc:
            logger.warning("%s unreachable: %s", method, type(exc).__name__)
            raise AuthUnavailableError(f"{method} unreachable") from None
        if response.status_code == httpx.codes.BAD_REQUEST:
            self._refused(method, response)
        if response.status_code != httpx.codes.OK:
            logger.warning("%s failed with HTTP %s", method, response.status_code)
            raise AuthUnavailableError(f"{method} failed")
        return response

    @staticmethod
    def _refused(method: str, response: httpx.Response) -> NoReturn:
        """Classify a 400 by its code. Neither the log nor the error holds Firebase's text."""
        try:
            code = str(response.json()["error"]["message"])
        except (ValueError, KeyError, TypeError):
            code = ""
        if any(code.startswith(known) for known in _TOO_MANY):
            raise TooManyAttemptsError(f"{method}: too many attempts")
        if any(code.startswith(known) for known in _NOT_SET_UP):
            logger.error("%s: this sign-in method is not set up in the Firebase project", method)
            raise AuthUnavailableError(f"{method} is not set up")
        logger.info("%s refused the identity", method)
        raise SessionRejectedError(f"{method} refused the identity")
