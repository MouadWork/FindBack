"""Production-mode session-cookie signatures, offline (Phase 6 step 9, decision D9-2).

The Auth emulator never checks signatures: firebase-admin skips the RS256 check
whenever ``FIREBASE_AUTH_EMULATOR_HOST`` is set, so no emulator test can show that a
forged or altered cookie is refused. This module runs ``FirebaseAdminAuth`` in
production mode (no emulator variable) with three SDK internals replaced, all through
``monkeypatch`` and only for these tests:

* ``google.oauth2.id_token._fetch_certs`` returns a test certificate instead of
  downloading Google's session-cookie keys;
* ``firebase_admin.credentials.ApplicationDefault.get_credential`` returns anonymous
  credentials, so no Application Default Credentials are looked up;
* ``firebase_admin._auth_client.Client._check_jwt_revoked_or_disabled`` raises a marker,
  so a correctly signed cookie stops at the revocation lookup instead of calling the
  Firebase API.

Everything else is the SDK's real production path: header, ``aud``/``iss``/``sub``
checks and the RS256 signature check. These are private names: a firebase-admin or
google-auth upgrade that renames or restructures them makes these tests fail (not the
application), and they must then be pointed at the new names. Pinned versions:
firebase-admin 7.8.0, google-auth 2.63.4. The network guard stays active throughout.
"""

import base64
import datetime
import json
import time
from collections.abc import Iterator, Mapping
from functools import cache
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from firebase_admin import _auth_client, credentials
from google.auth.credentials import AnonymousCredentials
from google.oauth2 import id_token as google_id_token

from findback_backend.auth.sessions import FirebaseAdminAuth, SessionRejectedError
from findback_backend.settings import ALL_EMULATOR_VARS

PROJECT_ID = "findback-campus-prod"
ISSUER = f"https://session.firebase.google.com/{PROJECT_ID}"
KEY_ID = "test-session-key"


class ReachedRevocationCheck(Exception):  # noqa: N818 (a marker, not an error)
    """Raised where firebase-admin would ask Firebase whether the user was revoked."""


@cache
def private_key(name: str = "firebase") -> rsa.RSAPrivateKey:
    del name  # one key per name
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def certificate_pem(key: rsa.RSAPrivateKey) -> str:
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-session-cookie")])
    now = datetime.datetime.now(datetime.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    return certificate.public_bytes(serialization.Encoding.PEM).decode("ascii")


def _segment(value: Mapping[str, Any]) -> str:
    raw = json.dumps(value, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def session_claims(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": PROJECT_ID,
        "sub": "u-amine",
        "user_id": "u-amine",
        "auth_time": now - 10,
        "iat": now - 10,
        "exp": now + 3600,
    }
    claims.update(overrides)
    return claims


def sign(header: Mapping[str, Any], claims: Mapping[str, Any], key: rsa.RSAPrivateKey) -> str:
    signed = f"{_segment(header)}.{_segment(claims)}"
    signature = key.sign(signed.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return f"{signed}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode('ascii')}"


HEADER = {"alg": "RS256", "kid": KEY_ID, "typ": "JWT"}


class Recorded:
    def __init__(self) -> None:
        self.cert_fetches: list[str] = []
        self.revocation_checks: list[dict[str, Any]] = []


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[FirebaseAdminAuth, Recorded]]:
    for name in ALL_EMULATOR_VARS:
        monkeypatch.delenv(name, raising=False)
    recorded = Recorded()
    certs = {KEY_ID: certificate_pem(private_key())}

    def fetch_certs(request: object, certs_url: str) -> dict[str, str]:
        del request
        recorded.cert_fetches.append(certs_url)
        return certs

    def revocation_check(
        self: object, verified_claims: dict[str, Any], exc_type: object, label: str
    ) -> None:
        del self, exc_type, label
        recorded.revocation_checks.append(dict(verified_claims))
        raise ReachedRevocationCheck

    def no_credentials(self: object) -> AnonymousCredentials:
        del self  # no Application Default Credentials lookup, no metadata server
        return AnonymousCredentials()  # type: ignore[no-untyped-call]

    monkeypatch.setattr(google_id_token, "_fetch_certs", fetch_certs)
    monkeypatch.setattr(credentials.ApplicationDefault, "get_credential", no_credentials)
    monkeypatch.setattr(_auth_client.Client, "_check_jwt_revoked_or_disabled", revocation_check)
    auth = FirebaseAdminAuth(PROJECT_ID, uses_emulator=False)
    yield auth, recorded
    auth.close()


def test_correctly_signed_cookie_reaches_the_revocation_check(
    production: tuple[FirebaseAdminAuth, Recorded],
) -> None:
    auth, recorded = production
    with pytest.raises(ReachedRevocationCheck):
        auth.verify_session_cookie(sign(HEADER, session_claims(), private_key()))
    assert recorded.cert_fetches  # the signature was checked against the test certificate
    ((claims,),) = [recorded.revocation_checks]
    assert claims["uid"] == "u-amine"


def test_cookie_signed_with_another_key_is_refused(
    production: tuple[FirebaseAdminAuth, Recorded],
) -> None:
    auth, recorded = production
    forged = sign(HEADER, session_claims(), private_key("attacker"))
    with pytest.raises(SessionRejectedError):
        auth.verify_session_cookie(forged)
    assert recorded.cert_fetches  # refused by the signature check itself
    assert recorded.revocation_checks == []


@pytest.mark.parametrize(
    "change",
    [{"sub": "u-someone-else", "user_id": "u-someone-else"}, {"exp": int(time.time()) + 10**6}],
    ids=["another user", "longer expiry"],
)
def test_cookie_altered_after_signing_is_refused(
    production: tuple[FirebaseAdminAuth, Recorded], change: dict[str, Any]
) -> None:
    auth, recorded = production
    genuine = sign(HEADER, session_claims(), private_key())
    head, _, signature = genuine.split(".")
    altered = f"{head}.{_segment(session_claims(**change))}.{signature}"
    with pytest.raises(SessionRejectedError):
        auth.verify_session_cookie(altered)
    assert recorded.cert_fetches  # refused by the signature check itself
    assert recorded.revocation_checks == []


@pytest.mark.parametrize(
    "header",
    [{"alg": "none", "kid": KEY_ID, "typ": "JWT"}, {"alg": "none", "typ": "JWT"}],
    ids=["alg none with kid", "alg none"],
)
def test_unsigned_cookie_is_refused(
    production: tuple[FirebaseAdminAuth, Recorded], header: dict[str, Any]
) -> None:
    auth, recorded = production
    unsigned = f"{_segment(header)}.{_segment(session_claims())}."
    with pytest.raises(SessionRejectedError):
        auth.verify_session_cookie(unsigned)
    assert recorded.revocation_checks == []


def test_unknown_key_id_is_refused(production: tuple[FirebaseAdminAuth, Recorded]) -> None:
    auth, recorded = production
    other = sign({**HEADER, "kid": "rotated-away"}, session_claims(), private_key())
    with pytest.raises(SessionRejectedError):
        auth.verify_session_cookie(other)
    assert recorded.revocation_checks == []
