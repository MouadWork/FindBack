"""HMAC-SHA256 signed tokens (security/tokens.py, Phase 6 step 4)."""

import base64
import hmac
import json
from typing import Any

import pytest

from findback_backend.security.tokens import (
    MAX_TOKEN_CHARS,
    MAX_TTL_SECONDS,
    InvalidTokenError,
    TokenPurpose,
    TokenSigner,
    VerifiedToken,
    _b64decode,
    _b64encode,
    _purpose_key,
)
from tests.fakes.clock import FakeClock

KEY = b"k" * 32
OTHER_KEY = b"o" * 32
START_MS = 1_700_000_000_000  # a whole second
STATE = TokenPurpose.OAUTH_STATE
TICKET = TokenPurpose.LOGOUT_TICKET


def make(
    clock: FakeClock | None = None, keys: dict[str, bytes] | None = None, active: str = "k1"
) -> TokenSigner:
    return TokenSigner(keys or {"k1": KEY}, active, clock=clock or FakeClock(START_MS))


def payload(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "v": 1,
        "pur": STATE.value,
        "iat": START_MS // 1000,
        "exp": START_MS // 1000 + 60,
        "jti": "abc",
        "dat": {},
    }
    base.update(changes)
    return base


def forge(
    body: dict[str, Any] | bytes,
    purpose: TokenPurpose = STATE,
    key: bytes = KEY,
    key_id: str = "k1",
    version: str = "v1",
) -> str:
    """A token with a *valid* signature over an arbitrary body."""
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    signed = f"{version}.{key_id}.{_b64encode(raw)}"
    mac = hmac.new(_purpose_key(key, purpose), signed.encode(), "sha256").digest()
    return f"{signed}.{_b64encode(mac)}"


def reason(signer: TokenSigner, token: object, purpose: TokenPurpose = STATE) -> str:
    with pytest.raises(InvalidTokenError) as info:
        signer.verify(token, purpose)
    assert str(info.value) == "invalid token"
    return info.value.reason


# --- valid tokens ---------------------------------------------------------------------


def test_round_trip_returns_purpose_times_id_and_data() -> None:
    signer = make()
    token = signer.sign(STATE, 600, {"state": "s", "nonce": "n", "n": 3, "ok": True})
    verified = signer.verify(token, STATE)
    assert verified == VerifiedToken(
        purpose=STATE,
        issued_at=START_MS // 1000,
        expires_at=START_MS // 1000 + 600,
        token_id=verified.token_id,
        data={"state": "s", "nonce": "n", "n": 3, "ok": True},
    )
    assert len(_b64decode(verified.token_id)) == 16


def test_token_format_is_version_key_id_body_signature() -> None:
    token = make().sign(STATE, 60)
    version, key_id, body, signature = token.split(".")
    assert (version, key_id) == ("v1", "k1")
    assert json.loads(_b64decode(body)) == {
        "v": 1,
        "pur": "oauth_state",
        "iat": START_MS // 1000,
        "exp": START_MS // 1000 + 60,
        "jti": json.loads(_b64decode(body))["jti"],
        "dat": {},
    }
    assert len(_b64decode(signature)) == 32
    assert token.isascii()
    assert "=" not in token


@pytest.mark.parametrize("purpose", list(TokenPurpose))
def test_every_purpose_round_trips(purpose: TokenPurpose) -> None:
    signer = make()
    assert signer.verify(signer.sign(purpose, 60, {"x": 1}), purpose).data == {"x": 1}


def test_token_ids_are_unique() -> None:
    signer = make()
    ids = {signer.verify(signer.sign(TICKET, 60), TICKET).token_id for _ in range(200)}
    assert len(ids) == 200


def test_payload_contains_only_the_given_data() -> None:
    body = make().sign(TICKET, 60, {"uid": "u1"}).split(".")[2]
    assert json.loads(_b64decode(body))["dat"] == {"uid": "u1"}


def test_default_clock_is_the_system_clock() -> None:
    signer = TokenSigner({"k1": KEY}, "k1")
    assert signer.verify(signer.sign(STATE, 60), STATE).purpose is STATE


def test_signature_is_compared_in_constant_time(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[bytes, bytes]] = []
    real = hmac.compare_digest

    def spy(a: bytes, b: bytes) -> bool:
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(hmac, "compare_digest", spy)
    signer = make()
    signer.verify(signer.sign(STATE, 60), STATE)
    assert len(calls) == 1
    assert all(len(side) == 32 for side in calls[0])


# --- tampering, keys and purposes -----------------------------------------------------


def test_tampered_payload_is_refused() -> None:
    signer = make()
    version, key_id, body, signature = signer.sign(TICKET, 60, {"uid": "alice"}).split(".")
    claims = json.loads(_b64decode(body))
    claims["dat"]["uid"] = "mallory"
    forged_body = _b64encode(json.dumps(claims).encode())
    assert reason(signer, f"{version}.{key_id}.{forged_body}.{signature}", TICKET) == (
        "bad_signature"
    )


def test_tampered_signature_is_refused() -> None:
    signer = make()
    token = signer.sign(STATE, 60)
    head, signature = token.rsplit(".", 1)
    flipped = ("B" if signature[0] == "A" else "A") + signature[1:]
    assert reason(signer, f"{head}.{flipped}") == "bad_signature"


def test_tampered_expiry_is_refused() -> None:
    signer = make()
    version, key_id, body, signature = signer.sign(STATE, 60).split(".")
    claims = json.loads(_b64decode(body))
    claims["exp"] += 3600
    forged_body = _b64encode(json.dumps(claims).encode())
    assert reason(signer, f"{version}.{key_id}.{forged_body}.{signature}") == "bad_signature"


def test_key_id_is_covered_by_the_signature() -> None:
    signer = make(keys={"k1": KEY, "k2": KEY})
    _, _, body, signature = signer.sign(STATE, 60).split(".")
    assert reason(signer, f"v1.k2.{body}.{signature}") == "bad_signature"


def test_wrong_signing_key_is_refused() -> None:
    token = make(keys={"k1": OTHER_KEY}).sign(STATE, 60)
    assert reason(make(), token) == "bad_signature"


def test_unknown_key_id_is_refused() -> None:
    token = make(keys={"k9": KEY}, active="k9").sign(STATE, 60)
    assert reason(make(), token) == "unknown_key"


def test_key_rotation_keeps_old_tokens_until_the_old_key_is_removed() -> None:
    clock = FakeClock(START_MS)
    old = make(clock, {"k1": KEY}, "k1").sign(STATE, 60)
    rotated = make(clock, {"k1": KEY, "k2": OTHER_KEY}, "k2")
    new = rotated.sign(STATE, 60)
    assert new.split(".")[1] == "k2"
    assert rotated.verify(old, STATE).purpose is STATE
    assert rotated.verify(new, STATE).purpose is STATE
    assert reason(make(clock, {"k2": OTHER_KEY}, "k2"), old) == "unknown_key"


def test_wrong_purpose_is_refused_by_the_derived_key() -> None:
    signer = make()
    assert reason(signer, signer.sign(STATE, 60), TICKET) == "bad_signature"


@pytest.mark.parametrize("signed_for", list(TokenPurpose))
@pytest.mark.parametrize("checked_as", list(TokenPurpose))
def test_no_purpose_verifies_as_another(signed_for: TokenPurpose, checked_as: TokenPurpose) -> None:
    signer = make()
    token = signer.sign(signed_for, 60)
    if signed_for is checked_as:
        assert signer.verify(token, checked_as).purpose is checked_as
    else:
        assert reason(signer, token, checked_as) == "bad_signature"


def test_purpose_keys_differ_from_each_other_and_from_the_master_key() -> None:
    derived = {_purpose_key(KEY, purpose) for purpose in TokenPurpose}
    assert len(derived) == len(TokenPurpose)
    assert KEY not in derived


def test_purpose_claim_is_checked_too() -> None:
    # Signed with the oauth_state key but claiming another purpose: defence in depth.
    token = forge(payload(pur=TICKET.value), purpose=STATE)
    assert reason(make(), token, STATE) == "wrong_purpose"


# --- expiry ---------------------------------------------------------------------------


def test_token_is_valid_until_the_last_millisecond_before_exp() -> None:
    clock = FakeClock(START_MS)
    signer = make(clock)
    token = signer.sign(STATE, 60)
    clock.advance(60_000 - 1)
    assert signer.verify(token, STATE).expires_at == START_MS // 1000 + 60
    clock.advance(1)
    assert reason(signer, token) == "expired"


def test_one_second_token_expires_after_one_second() -> None:
    clock = FakeClock(START_MS)
    signer = make(clock)
    token = signer.sign(TICKET, 1)
    clock.advance(999)
    signer.verify(token, TICKET)
    clock.advance(1)
    assert reason(signer, token, TICKET) == "expired"


def test_issue_time_is_floored_to_the_second() -> None:
    # Issued 999 ms into a second: the token lives 59.001 s, never longer than its TTL.
    clock = FakeClock(START_MS + 999)
    signer = make(clock)
    token = signer.sign(STATE, 60)
    assert signer.verify(token, STATE).issued_at == START_MS // 1000
    clock.advance(59_000)
    signer.verify(token, STATE)
    clock.advance(1)
    assert reason(signer, token) == "expired"


def test_expired_check_runs_only_after_the_signature() -> None:
    clock = FakeClock(START_MS)
    signer = make(clock)
    head, _ = signer.sign(STATE, 60).rsplit(".", 1)
    clock.advance(3_600_000)
    assert reason(signer, f"{head}.{_b64encode(b'x' * 32)}") == "bad_signature"


# --- versions -------------------------------------------------------------------------


@pytest.mark.parametrize("version", ["v2", "v0", "V1", "1", ""])
def test_unknown_version_prefix_is_refused(version: str) -> None:
    _, key_id, body, signature = make().sign(STATE, 60).split(".")
    assert reason(make(), f"{version}.{key_id}.{body}.{signature}") == "unsupported_version"


@pytest.mark.parametrize("value", [2, 0, "1", True, 1.0, None])
def test_unknown_payload_version_is_refused(value: object) -> None:
    assert reason(make(), forge(payload(v=value))) == "unsupported_version"


# --- malformed input ------------------------------------------------------------------


@pytest.mark.parametrize(
    "token",
    [
        None,
        123,
        b"v1.k1.a.b",
        "",
        ".",
        "v1.k1.body",
        "v1.k1.a.b.c",
        "v1.k1..AAAA",
        "v1.k1.AAAA.",
        "v1.k1.AA+A.AAAA",
        "v1.k1.AA/A.AAAA",
        "v1.k1.AAAA==.AAAA",
        "v1.k1.A.AAAA",
        "v1.k1.AAAA.A",
        "v1.k1.AAAA.AA AA",
        "v1.k1.\u00c4AAA.AAAA",
        "v1.k1.AAAA.AAAA",  # signature decodes but is 3 bytes, not 32
    ],
)
def test_malformed_tokens_are_refused(token: object) -> None:
    assert reason(make(), token) == "malformed"


def test_overlong_token_is_refused_before_parsing() -> None:
    assert reason(make(), "v1.k1." + "A" * MAX_TOKEN_CHARS + ".AAAA") == "malformed"


def test_non_canonical_base64_is_refused() -> None:
    # The unused low bits of the last signature character change the text but not the
    # bytes; accepting that would let one ticket appear under two different strings.
    signer = make()
    token = signer.sign(TICKET, 60)
    head, signature = token.rsplit(".", 1)
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    twin = signature[:-1] + alphabet[alphabet.index(signature[-1]) ^ 1]
    lenient = base64.urlsafe_b64decode(twin + "=")
    assert lenient == base64.urlsafe_b64decode(signature + "=")
    assert reason(signer, f"{head}.{twin}", TICKET) == "malformed"


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"\xff\xfe",
        b"[1, 2]",
        b'"text"',
        b'{"v": NaN, "pur": "oauth_state", "iat": 1, "exp": 2, "jti": "j", "dat": {}}',
    ],
)
def test_signed_but_unreadable_body_is_refused(body: bytes) -> None:
    assert reason(make(), forge(body)) == "malformed"


@pytest.mark.parametrize(
    "changes",
    [
        {"iat": "1700000000"},
        {"exp": "1700000060"},
        {"iat": True},
        {"exp": 1.5e9},
        {"exp": START_MS // 1000},  # exp == iat
        {"exp": START_MS // 1000 - 1},  # exp before iat
        {"exp": START_MS // 1000 + MAX_TTL_SECONDS + 1},
        {"jti": ""},
        {"jti": 7},
        {"dat": []},
        {"dat": "x"},
    ],
)
def test_signed_but_invalid_claims_are_refused(changes: dict[str, Any]) -> None:
    assert reason(make(), forge(payload(**changes))) == "malformed"


def test_missing_or_extra_claims_are_refused() -> None:
    missing = payload()
    del missing["jti"]
    assert reason(make(), forge(missing)) == "malformed"
    assert reason(make(), forge(payload(uid="u1"))) == "malformed"


def test_longest_allowed_lifetime_is_accepted() -> None:
    token = forge(payload(exp=START_MS // 1000 + MAX_TTL_SECONDS))
    assert make().verify(token, STATE).expires_at == START_MS // 1000 + MAX_TTL_SECONDS


def test_error_message_never_contains_the_token() -> None:
    marker = "MARKERTEXT"
    with pytest.raises(InvalidTokenError) as info:
        make().verify(f"v1.k1.{marker}.{marker}", STATE)
    assert marker not in str(info.value)
    assert marker not in repr(info.value)
    assert info.value.args == ("invalid token",)


# --- signing and construction ---------------------------------------------------------


@pytest.mark.parametrize("ttl", [0, -1, MAX_TTL_SECONDS + 1, True, 1.5, "60"])
def test_invalid_ttl_is_refused_when_signing(ttl: Any) -> None:
    with pytest.raises(ValueError, match="ttl_seconds"):
        make().sign(STATE, ttl)


def test_ttl_bounds_are_inclusive() -> None:
    signer = make()
    assert signer.verify(signer.sign(STATE, 1), STATE).expires_at == START_MS // 1000 + 1
    longest = signer.sign(STATE, MAX_TTL_SECONDS)
    assert signer.verify(longest, STATE).expires_at == START_MS // 1000 + MAX_TTL_SECONDS


def test_data_that_is_not_json_is_refused_when_signing() -> None:
    with pytest.raises(ValueError, match="not JSON compliant"):
        make().sign(STATE, 60, {"x": float("nan")})
    with pytest.raises(TypeError):
        make().sign(STATE, 60, {"x": object()})


def test_data_too_large_for_a_token_is_refused_when_signing() -> None:
    with pytest.raises(ValueError, match="too large"):
        make().sign(STATE, 60, {"x": "a" * MAX_TOKEN_CHARS})


@pytest.mark.parametrize(
    ("keys", "active", "message"),
    [
        ({}, "k1", "at least one"),
        ({"k1": b"x" * 31}, "k1", "at least 32 bytes"),
        ({"k.1": KEY}, "k.1", "key IDs"),
        ({"": KEY}, "", "key IDs"),
        ({"k" * 17: KEY}, "k" * 17, "key IDs"),
        ({"k1": KEY}, "k2", "active key ID"),
    ],
)
def test_invalid_key_configuration_is_refused(
    keys: dict[str, bytes], active: str, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        TokenSigner(keys, active)


def test_error_for_short_key_does_not_echo_the_key() -> None:
    with pytest.raises(ValueError, match="at least 32 bytes") as info:
        TokenSigner({"k1": b"SECRETKEYVALUE"}, "k1")
    assert "SECRETKEYVALUE" not in str(info.value)


def test_thirty_two_byte_key_is_enough() -> None:
    signer = TokenSigner({"k1": b"\x00" * 32}, "k1", clock=FakeClock(START_MS))
    assert signer.verify(signer.sign(STATE, 60), STATE).purpose is STATE
