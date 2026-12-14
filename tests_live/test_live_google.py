# ruff: noqa: S101 (assert is how pytest tests are written; see pyproject.toml for tests/)
"""L6 and L7: the app's own Google and Firebase clients against the real endpoints.

L6 uses a Google-signed ID token for the service account. It proves the live signature
check, not a user's sign-in: the browser flow is Phase 6B-2.

L7 sends deliberately invalid input, so nothing is created. A wrong API key or client
secret would also be refused; checking Google's error code rules that out. L7 is
skipped while its two values are missing from the environment file.
"""

import json
from dataclasses import dataclass

import pytest
from google.auth import jwt as google_jwt
from google.auth.transport.requests import Request
from google.oauth2 import service_account
from tests_live._allowlist import AllowlistTransport, allowlisted_session
from tests_live._gate import OAUTH_CLIENT_SECRET, WEB_API_KEY, LiveConfig

from findback_backend.auth.firebase_identity import PRODUCTION_BASE_URL, FirebaseIdentity
from findback_backend.auth.google_oauth import (
    GOOGLE_ISSUERS,
    GoogleSignInRejectedError,
    HttpGoogleOAuthClient,
)
from findback_backend.auth.sessions import SessionRejectedError

PLACEHOLDER_ORIGIN = "https://findback-live.invalid"  # never contacted
REDIRECT_URI = PLACEHOLDER_ORIGIN + "/api/v1/auth/google/callback"
UNUSED = "unused-in-token-verification"
OTHER_CLIENT_ID = "another-client.apps.googleusercontent.com"


@dataclass(frozen=True, repr=False)
class GoogleToken:
    value: str


@pytest.fixture(scope="module")
def google_token(live: LiveConfig) -> GoogleToken:
    """One real Google-signed ID token whose audience is our OAuth client ID."""
    credentials = service_account.IDTokenCredentials.from_service_account_file(  # type: ignore[no-untyped-call]
        str(live.key_file), target_audience=live.oauth_client_id
    )
    credentials.refresh(Request(session=allowlisted_session()))
    return GoogleToken(credentials.token)


# --- L6: live RS256 verification of a Google ID token ---------------------------------


def test_google_token_is_verified_against_the_live_certificates(
    live: LiveConfig, google_token: GoogleToken
) -> None:
    transport = AllowlistTransport()
    client = HttpGoogleOAuthClient(live.oauth_client_id, UNUSED, REDIRECT_URI, transport=transport)
    claims = client.verify_id_token(google_token.value)
    assert claims["aud"] == live.oauth_client_id
    assert claims["iss"] in GOOGLE_ISSUERS
    assert claims["sub"]
    header = google_jwt.decode_header(google_token.value)  # type: ignore[no-untyped-call]
    assert header["alg"] == "RS256"
    assert header["kid"] in json.loads(transport.body)


def test_google_token_for_another_audience_is_refused(
    live: LiveConfig, google_token: GoogleToken
) -> None:
    transport = AllowlistTransport()
    HttpGoogleOAuthClient(
        live.oauth_client_id, UNUSED, REDIRECT_URI, transport=transport
    ).verify_id_token(google_token.value)
    # Same token, same certificates: only the expected audience differs.
    other = HttpGoogleOAuthClient(
        OTHER_CLIENT_ID, UNUSED, REDIRECT_URI, transport=transport.replay()
    )
    with pytest.raises(GoogleSignInRejectedError):
        other.verify_id_token(google_token.value)


# --- L7: real refusals are refusals, not outages --------------------------------------


def test_made_up_code_is_refused_by_the_real_token_endpoint(live: LiveConfig) -> None:
    if live.oauth_client_secret is None:
        pytest.skip(f"needs {OAUTH_CLIENT_SECRET}")
    transport = AllowlistTransport()
    client = HttpGoogleOAuthClient(
        live.oauth_client_id,
        live.oauth_client_secret.get_secret_value(),
        # Firebase's own handler, registered on the Web client. It is only named in the
        # request, never opened.
        f"https://{live.project_id}.firebaseapp.com/__/auth/handler",
        transport=transport,
    )
    with pytest.raises(GoogleSignInRejectedError):
        client.exchange_code("made-up-code", "v" * 43)
    assert json.loads(transport.body)["error"] == "invalid_grant"  # not invalid_client


def test_garbage_google_token_is_refused_by_the_real_identity_toolkit(live: LiveConfig) -> None:
    if live.web_api_key is None:
        pytest.skip(f"needs {WEB_API_KEY}")
    transport = AllowlistTransport()
    identity = FirebaseIdentity(
        PRODUCTION_BASE_URL,
        live.web_api_key.get_secret_value(),
        PLACEHOLDER_ORIGIN,
        transport=transport,
    )
    with pytest.raises(SessionRejectedError):
        identity.sign_in_with_google("not-a-google-token")
    message = json.loads(transport.body)["error"]["message"]
    assert message.startswith("INVALID_IDP_RESPONSE")  # not a bad key or a disabled provider
