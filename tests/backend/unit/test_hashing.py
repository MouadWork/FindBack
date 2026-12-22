"""Canonical JSON and SHA-256 used by idempotency fingerprints."""

import pytest

from findback_backend.security.hashing import canonical_json, sha256_hex


def test_canonical_json_is_order_and_whitespace_independent() -> None:
    a = canonical_json({"b": 1, "a": [1, {"y": 2, "x": 1}]})
    b = canonical_json({"a": [1, {"x": 1, "y": 2}], "b": 1})
    assert a == b == '{"a":[1,{"x":1,"y":2}],"b":1}'


def test_canonical_json_keeps_non_ascii_text() -> None:
    text = "caf" + chr(0xE9)
    assert canonical_json({"t": text}) == '{"t":"' + text + '"}'


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_canonical_json_refuses_non_finite_numbers(value: float) -> None:
    with pytest.raises(ValueError, match="JSON"):
        canonical_json({"n": value})


def test_sha256_hex_known_value() -> None:
    assert sha256_hex("abc") == ("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
