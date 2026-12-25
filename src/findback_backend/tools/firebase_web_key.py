"""Print the Web API key of the Firebase project that this computer's service account names.

    GOOGLE_APPLICATION_CREDENTIALS=key.json python -m findback_backend.tools.firebase_web_key

For ``scripts/run_backend.ps1 -FirebaseKeyFile``, so that nobody has to copy the key from the
console (Project settings, General). The key is not a secret: it only says which project a
sign-in belongs to. One read-only request to Google; nothing is changed or stored.
"""

import sys
from collections.abc import Mapping
from typing import Any, Final

import google.auth
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession
from requests import RequestException

CONFIG_URL: Final = "https://identitytoolkit.googleapis.com/admin/v2/projects/{project}/config"
SCOPES: Final = ("https://www.googleapis.com/auth/cloud-platform",)
TIMEOUT_SECONDS: Final = 15
EMAIL_OFF: Final = (
    "Email/Password sign-in is off in this Firebase project. Turn it on in the console: "
    "Authentication, Sign-in method."
)


class FirebaseProjectError(Exception):
    """The key could not be read. The message is safe to print."""


def project_config() -> Mapping[str, Any]:
    """The project's sign-in configuration (Identity Toolkit), read as the service account."""
    try:
        credentials, project = google.auth.default(scopes=SCOPES)
        # google-auth's requests adapter has no type annotations.
        with AuthorizedSession(credentials) as session:  # type: ignore[no-untyped-call]
            answer = session.request(  # type: ignore[no-untyped-call]
                "GET", CONFIG_URL.format(project=project), timeout=TIMEOUT_SECONDS
            )
        if answer.status_code != 200:
            raise FirebaseProjectError(f"Firebase refused the request (HTTP {answer.status_code}).")
        config = answer.json()
    except (GoogleAuthError, RequestException) as error:
        raise FirebaseProjectError(
            f"Google did not accept the service account, or there is no internet connection "
            f"({type(error).__name__})."
        ) from None
    return config if isinstance(config, Mapping) else {}


def web_api_key(config: Mapping[str, Any]) -> str:
    key = config.get("client", {}).get("apiKey")
    if not isinstance(key, str) or not key:
        raise FirebaseProjectError("Firebase did not name a Web API key for this project.")
    return key


def email_sign_in_enabled(config: Mapping[str, Any]) -> bool:
    return config.get("signIn", {}).get("email", {}).get("enabled") is True


def main() -> int:
    try:
        config = project_config()
        key = web_api_key(config)
    except FirebaseProjectError as error:
        print(error, file=sys.stderr)
        return 1
    if not email_sign_in_enabled(config):
        print(EMAIL_OFF, file=sys.stderr)
    print(key)
    return 0


if __name__ == "__main__":
    sys.exit(main())
