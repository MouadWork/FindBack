"""Google OAuth code flow (auth/google_oauth.py): state, nonce, PKCE and the real client.

Everything runs offline: Google's endpoints are an httpx ``MockTransport`` and its ID
tokens are signed with a throwaway RSA key and self-signed certificate (P6-12).
"""

import base64
import datetime
import hmac
import json
import time
from collections.abc import Callable, Mapping
from functools import cache
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID

from findback_backend.auth.google_oauth import (
    AUTHORIZATION_ENDPOINT,
    CALLBACK_PATH,
    CERTS_URL,
    GOOGLE_HTTP_TIMEOUT_SECONDS,
    OAUTH_STATE_TTL_SECONDS,
    TOKEN_ENDPOINT,
    GoogleSignInRejectedError,
    HttpGoogleOAuthClient,
    OAuthStart,
    google_id_token_for,
    new_oauth_start,
    open_oauth_start,
    pkce_challenge,
    same_secret,
    seal_oauth_start,
)
from findback_backend.auth.sessions import AuthUnavailableError
from findback_backend.security.tokens import TokenPurpose, TokenSigner
from findback_backend.settings import Environment
from tests._factories import settings_for
from tests.fakes.clock import FakeClock

CLIENT_ID = "client-id.apps.googleusercontent.com"
CLIENT_SECRET = "client-secret-value"  # noqa: S105 (a test value, not a secret)
REDIRECT_URI = "https://api.findback.example.edu" + CALLBACK_PATH
KEY_ID = "test-key-1"
SECRET_DETAIL = "invalid_grant: secret detail from Google"  # noqa: S105 (not a secret)
CODE = "4/0Aexample-code"
VERIFIER = "v" * 43
NONCE = "n" * 43

Handler = Callable[[httpx.Request], httpx.Response]


# --- Test keys, certificates and tokens ---------------------------------------------


@cache
def private_key(name: str = "google") -> rsa.RSAPrivateKey:
    del name  # one key per name
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def certificate_pem(key: rsa.RSAPrivateKey) -> str:
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-google")])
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


def google_claims(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "109876543210",
        "email": "amine@example.edu",
        "nonce": NONCE,
        "iat": now,
        "exp": now + 3600,
    }
    claims.update(overrides)
    return {name: value for name, value in claims.items() if value is not None}


def signed_token(
    claims: Mapping[str, Any],
    *,
    key: rsa.RSAPrivateKey | None = None,
    header: Mapping[str, Any] | None = None,
) -> str:
    signing_key = key if key is not None else private_key()
    head = header if header is not None else {"alg": "RS256", "kid": KEY_ID, "typ": "JWT"}
    signed = f"{_segment(head)}.{_segment(claims)}"
    signature = signing_key.sign(signed.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return f"{signed}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode('ascii')}"


def unsigned_token(claims: Mapping[str, Any]) -> str:
    return f"{_segment({'alg': 'none', 'kid': KEY_ID})}.{_segment(claims)}."


# --- Mock Google ----------------------------------------------------------------------


class Recorded:
    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)


def client_with(handler: Handler) -> tuple[HttpGoogleOAuthClient, Recorded]:
    recorded = Recorded(handler)
    client = HttpGoogleOAuthClient(
        CLIENT_ID, CLIENT_SECRET, REDIRECT_URI, transport=httpx.MockTransport(recorded)
    )
    return client, recorded


def answer(status: int, body: object = None, *, text: str | None = None) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        if text is not None:
            return httpx.Response(status, text=text)
        return httpx.Response(status, json=body)

    return handler


def raising(error: Exception) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        raise error

    return handler


def certs_answer(certs: object | None = None) -> Handler:
    served = certs if certs is not None else {KEY_ID: certificate_pem(private_key())}
    return answer(200, served)


def signer(clock: FakeClock | None = None, key: bytes = b"k" * 32) -> TokenSigner:
    return TokenSigner({"k1": key}, "k1", clock=clock or FakeClock())


# --- PKCE, state and nonce ------------------------------------------------------------


def test_pkce_challenge_matches_the_rfc_7636_example() -> None:
    # RFC 7636 appendix B.
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert pkce_challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_new_start_values_are_random_url_safe_and_long_enough() -> None:
    starts = [new_oauth_start() for _ in range(50)]
    values = [
        value for start in starts for value in (start.state, start.nonce, start.code_verifier)
    ]
    assert len(set(values)) == len(values)  # unique, and state != nonce != verifier
    for value in values:
        assert len(value) == 43  # 32 random bytes; 43 is also PKCE's minimum length
        assert set(value) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
    start = starts[0]
    assert start.code_challenge == pkce_challenge(start.code_verifier)


def test_sealed_start_round_trips() -> None:
    tokens = signer()
    start = new_oauth_start()
    assert open_oauth_start(tokens, seal_oauth_start(tokens, start)) == start


def test_sealed_start_is_signed_for_the_oauth_purpose_and_ten_minutes() -> None:
    tokens = signer()
    verified = tokens.verify(seal_oauth_start(tokens, new_oauth_start()), TokenPurpose.OAUTH_STATE)
    assert verified.expires_at - verified.issued_at == OAUTH_STATE_TTL_SECONDS == 600


def test_missing_state_cookie_is_refused() -> None:
    with pytest.raises(GoogleSignInRejectedError, match="no state cookie"):
        open_oauth_start(signer(), None)


def test_tampered_state_cookie_is_refused() -> None:
    tokens = signer()
    sealed = seal_oauth_start(tokens, new_oauth_start())
    head, key_id, body, signature = sealed.split(".")
    flipped = body[:-2] + ("A" if body[-2] != "A" else "B") + body[-1]
    with pytest.raises(GoogleSignInRejectedError, match="state cookie"):
        open_oauth_start(tokens, f"{head}.{key_id}.{flipped}.{signature}")


def test_expired_state_cookie_is_refused() -> None:
    clock = FakeClock()
    tokens = signer(clock)
    sealed = seal_oauth_start(tokens, new_oauth_start())
    clock.advance(OAUTH_STATE_TTL_SECONDS * 1000 - 1)
    open_oauth_start(tokens, sealed)  # still valid one millisecond before expiry
    clock.advance(1)
    with pytest.raises(GoogleSignInRejectedError, match="state cookie expired"):
        open_oauth_start(tokens, sealed)


def test_state_cookie_signed_with_another_key_is_refused() -> None:
    sealed = seal_oauth_start(signer(key=b"x" * 32), new_oauth_start())
    with pytest.raises(GoogleSignInRejectedError, match="state cookie bad_signature"):
        open_oauth_start(signer(), sealed)


def test_token_signed_for_another_purpose_is_refused() -> None:
    tokens = signer()
    start = new_oauth_start()
    data = {"state": start.state, "nonce": start.nonce, "verifier": start.code_verifier}
    ticket = tokens.sign(TokenPurpose.LOGOUT_TICKET, 60, data)
    with pytest.raises(GoogleSignInRejectedError, match="state cookie bad_signature"):
        open_oauth_start(tokens, ticket)


@pytest.mark.parametrize(
    "data",
    [
        {"state": "s" * 43, "nonce": "n" * 43},
        {"state": "s" * 43, "nonce": "n" * 43, "verifier": "v" * 43, "next": "x"},
        {"state": "s" * 42, "nonce": "n" * 43, "verifier": "v" * 43},
        {"state": "s" * 43, "nonce": 1, "verifier": "v" * 43},
        {"state": "s" * 43, "nonce": "n" * 43, "verifier": "v" * 42 + "!"},
    ],
)
def test_state_cookie_with_unexpected_contents_is_refused(data: dict[str, Any]) -> None:
    tokens = signer()
    with pytest.raises(GoogleSignInRejectedError, match="state cookie contents"):
        open_oauth_start(tokens, tokens.sign(TokenPurpose.OAUTH_STATE, 600, data))


@pytest.mark.parametrize(
    ("received", "expected"),
    [
        ("s" * 43, True),
        ("s" * 42 + "t", False),
        ("s" * 42, False),
        ("", False),
        (None, False),
        (43, False),
        (["s" * 43], False),
        ("s" * 42 + "\u00e9", False),
        ("s" * 5000, False),
    ],
)
def test_same_secret(received: object, expected: bool) -> None:
    assert same_secret("s" * 43, received) is expected


def test_same_secret_compares_in_constant_time(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[bytes, bytes]] = []
    original = hmac.compare_digest

    def spy(a: bytes, b: bytes) -> bool:
        calls.append((a, b))
        return original(a, b)

    monkeypatch.setattr(hmac, "compare_digest", spy)  # the module google_oauth uses
    assert same_secret("abc", "abc")
    assert calls == [(b"abc", b"abc")]


# --- google_id_token_for: nonce and subject ------------------------------------------


class StubClient:
    def __init__(self, claims: Mapping[str, Any]) -> None:
        self.claims = claims
        self.exchanged: list[tuple[str, str]] = []
        self.verified: list[str] = []

    def authorization_url(self, *, state: str, nonce: str, code_challenge: str) -> str:
        return f"https://google.test/?{state}{nonce}{code_challenge}"

    def exchange_code(self, code: str, code_verifier: str) -> str:
        self.exchanged.append((code, code_verifier))
        return "google.id.token"

    def verify_id_token(self, id_token: str) -> Mapping[str, Any]:
        self.verified.append(id_token)
        return self.claims


START = OAuthStart(state="s" * 43, nonce=NONCE, code_verifier=VERIFIER)


def test_code_is_exchanged_with_the_verifier_and_the_token_verified() -> None:
    client = StubClient({"nonce": NONCE, "sub": "1"})
    assert google_id_token_for(client, START, CODE) == "google.id.token"
    assert client.exchanged == [(CODE, VERIFIER)]
    assert client.verified == ["google.id.token"]


@pytest.mark.parametrize("nonce", [None, "", "n" * 42 + "m", 7])
def test_wrong_or_missing_nonce_is_refused(nonce: object) -> None:
    claims: dict[str, Any] = {"sub": "1"}
    if nonce is not None:
        claims["nonce"] = nonce
    with pytest.raises(GoogleSignInRejectedError, match="nonce mismatch"):
        google_id_token_for(StubClient(claims), START, CODE)


@pytest.mark.parametrize("subject", [None, "", 12])
def test_missing_subject_is_refused(subject: object) -> None:
    claims: dict[str, Any] = {"nonce": NONCE}
    if subject is not None:
        claims["sub"] = subject
    with pytest.raises(GoogleSignInRejectedError, match="no subject"):
        google_id_token_for(StubClient(claims), START, CODE)


# --- HttpGoogleOAuthClient: configuration and the authorization URL ------------------


@pytest.mark.parametrize(("client_id", "secret"), [("", CLIENT_SECRET), (CLIENT_ID, "")])
def test_client_requires_id_and_secret(client_id: str, secret: str) -> None:
    with pytest.raises(ValueError, match="client ID and secret are required"):
        HttpGoogleOAuthClient(client_id, secret, REDIRECT_URI)


def test_prod_settings_build_the_client_with_the_configured_redirect_uri() -> None:
    client = HttpGoogleOAuthClient.from_settings(settings_for(Environment.PROD))
    assert client is not None
    url = client.authorization_url(state="s", nonce="n", code_challenge="c")
    query = parse_qs(urlsplit(url).query)
    assert query["redirect_uri"] == [REDIRECT_URI]
    assert query["client_id"] == [CLIENT_ID]


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize("env", [Environment.DEV, Environment.TEST])
def test_emulator_profiles_have_no_google_client(env: Environment) -> None:
    assert HttpGoogleOAuthClient.from_settings(settings_for(env)) is None


def test_authorization_url_carries_exactly_the_expected_parameters() -> None:
    client, recorded = client_with(answer(500))
    url = client.authorization_url(state="the-state", nonce="the-nonce", code_challenge="chal")
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == AUTHORIZATION_ENDPOINT
    assert parse_qs(parts.query, strict_parsing=True) == {
        "client_id": [CLIENT_ID],
        "redirect_uri": [REDIRECT_URI],
        "response_type": ["code"],
        "scope": ["openid email profile"],
        "state": ["the-state"],
        "nonce": ["the-nonce"],
        "code_challenge": ["chal"],
        "code_challenge_method": ["S256"],
        "prompt": ["select_account"],
    }
    assert CLIENT_SECRET not in url
    assert recorded.requests == []  # building the URL contacts nobody


# --- Code exchange --------------------------------------------------------------------


def test_code_exchange_request() -> None:
    token = signed_token(google_claims())
    client, recorded = client_with(answer(200, {"id_token": token, "access_token": "a"}))
    assert client.exchange_code(CODE, VERIFIER) == token
    (request,) = recorded.requests
    assert request.method == "POST"
    assert str(request.url) == TOKEN_ENDPOINT  # nothing in the query string
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    assert parse_qs(request.content.decode("ascii"), strict_parsing=True) == {
        "grant_type": ["authorization_code"],
        "code": [CODE],
        "code_verifier": [VERIFIER],
        "client_id": [CLIENT_ID],
        "client_secret": [CLIENT_SECRET],
        "redirect_uri": [REDIRECT_URI],
    }
    timeouts = request.extensions["timeout"]
    assert set(timeouts.values()) == {GOOGLE_HTTP_TIMEOUT_SECONDS}


@pytest.mark.parametrize("status", [400, 401])
def test_refused_code_exchange_is_a_rejection_without_detail(status: int) -> None:
    client, _ = client_with(answer(status, {"error": "invalid_grant", "x": SECRET_DETAIL}))
    with pytest.raises(GoogleSignInRejectedError) as caught:
        client.exchange_code(CODE, VERIFIER)
    assert str(caught.value) == "code exchange refused"


@pytest.mark.parametrize("status", [302, 403, 429, 500, 503])
def test_other_token_endpoint_answers_are_an_outage(status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(status, headers={"Location": "https://elsewhere.test/"})

    client, recorded = client_with(handler)
    with pytest.raises(AuthUnavailableError) as caught:
        client.exchange_code(CODE, VERIFIER)
    assert SECRET_DETAIL not in str(caught.value)
    assert len(recorded.requests) == 1  # redirects are never followed


@pytest.mark.parametrize(
    "error", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow"), httpx.ConnectTimeout("x")]
)
def test_unreachable_token_endpoint_is_an_outage(error: Exception) -> None:
    client, _ = client_with(raising(error))
    with pytest.raises(AuthUnavailableError, match="google token endpoint"):
        client.exchange_code(CODE, VERIFIER)


@pytest.mark.parametrize(
    "handler",
    [
        answer(200, text="not json"),
        answer(200, ["id_token"]),
        answer(200, {"access_token": "a"}),
        answer(200, {"id_token": 5}),
        answer(200, {"id_token": "not-a-jwt"}),
    ],
)
def test_unexpected_token_endpoint_answer_is_an_outage(handler: Handler) -> None:
    client, _ = client_with(handler)
    with pytest.raises(AuthUnavailableError, match="unexpected answer"):
        client.exchange_code(CODE, VERIFIER)


# --- ID token verification ------------------------------------------------------------


def test_valid_google_token_is_accepted() -> None:
    client, recorded = client_with(certs_answer())
    claims = client.verify_id_token(signed_token(google_claims()))
    assert claims["sub"] == "109876543210"
    assert claims["nonce"] == NONCE
    (request,) = recorded.requests
    assert request.method == "GET"
    assert str(request.url) == CERTS_URL
    assert set(request.extensions["timeout"].values()) == {GOOGLE_HTTP_TIMEOUT_SECONDS}


def test_both_google_issuer_spellings_are_accepted() -> None:
    client, _ = client_with(certs_answer())
    claims = client.verify_id_token(signed_token(google_claims(iss="accounts.google.com")))
    assert claims["iss"] == "accounts.google.com"


def test_certificates_are_fetched_for_every_verification() -> None:
    client, recorded = client_with(certs_answer())
    token = signed_token(google_claims())
    client.verify_id_token(token)
    client.verify_id_token(token)
    assert len(recorded.requests) == 2  # no cache (D7-2)


def test_clock_skew_of_up_to_a_minute_is_tolerated() -> None:
    client, _ = client_with(certs_answer())
    now = int(time.time())
    client.verify_id_token(signed_token(google_claims(iat=now - 3630, exp=now - 30)))


def test_no_key_id_checks_every_certificate() -> None:
    client, _ = client_with(certs_answer())
    client.verify_id_token(signed_token(google_claims(), header={"alg": "RS256", "typ": "JWT"}))


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(lambda: signed_token(google_claims(aud="another-client")), id="audience"),
        pytest.param(lambda: signed_token(google_claims(aud=None)), id="no audience"),
        pytest.param(lambda: signed_token(google_claims(iss="https://evil.test")), id="issuer"),
        pytest.param(lambda: signed_token(google_claims(iss=None)), id="no issuer"),
        pytest.param(lambda: signed_token(google_claims(exp=int(time.time()) - 120)), id="expired"),
        pytest.param(
            lambda: signed_token(google_claims(iat=int(time.time()) + 600)), id="issued later"
        ),
        pytest.param(lambda: signed_token(google_claims(exp=None)), id="no expiry"),
        pytest.param(
            lambda: signed_token(google_claims(), key=private_key("attacker")), id="signature"
        ),
        pytest.param(
            lambda: signed_token(
                google_claims(), header={"alg": "RS256", "kid": "unknown-key", "typ": "JWT"}
            ),
            id="unknown key id",
        ),
        pytest.param(lambda: unsigned_token(google_claims()), id="alg none"),
        pytest.param(
            lambda: signed_token(google_claims(), header={"alg": "HS256", "kid": KEY_ID}),
            id="alg HS256",
        ),
        pytest.param(lambda: "a.b.c", id="garbage"),
        pytest.param(lambda: "not a token", id="no segments"),
    ],
)
def test_bad_google_tokens_are_refused(token: Callable[[], str]) -> None:
    client, _ = client_with(certs_answer())
    with pytest.raises(GoogleSignInRejectedError, match="google id token"):
        client.verify_id_token(token())


@pytest.mark.parametrize(
    "handler",
    [
        pytest.param(raising(httpx.ConnectError("refused")), id="unreachable"),
        pytest.param(raising(httpx.ReadTimeout("slow")), id="timeout"),
        pytest.param(answer(500), id="500"),
        pytest.param(answer(302), id="redirect"),
        pytest.param(answer(200, text="not json"), id="not json"),
        pytest.param(answer(200, {}), id="empty"),
        pytest.param(answer(200, [1]), id="list"),
        pytest.param(answer(200, {KEY_ID: 5}), id="not a string"),
        pytest.param(answer(200, {KEY_ID: "not a certificate"}), id="not PEM"),
        pytest.param(answer(200, {KEY_ID: "\u00e9"}), id="not ASCII"),
    ],
)
def test_certificate_problems_are_an_outage(handler: Handler) -> None:
    client, _ = client_with(handler)
    with pytest.raises(AuthUnavailableError, match="google certificates"):
        client.verify_id_token(signed_token(google_claims()))


def test_rejection_messages_never_hold_the_token() -> None:
    token = signed_token(google_claims(aud="another-client"))
    client, _ = client_with(certs_answer())
    with pytest.raises(GoogleSignInRejectedError) as caught:
        client.verify_id_token(token)
    assert str(caught.value) == "google id token refused"
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__
