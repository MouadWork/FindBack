"""Photo check and approval tokens (security/photo_tokens.py, architecture section 8.4)."""

import base64

import pytest

from findback_backend.auth.logout_tickets import issue_logout_ticket
from findback_backend.security.photo_tokens import (
    THUMBNAIL_PREFIX,
    InvalidPhotoTokenError,
    issue_approval_token,
    issue_check_token,
    open_check_token,
    verify_approval,
)
from findback_backend.security.tokens import TokenPurpose, TokenSigner
from findback_contracts.enums import PhotoCheckResult
from tests.fakes.clock import FakeClock

PHOTO = b"original photo bytes"
THUMB = b"\xff\xd8exported thumbnail"
OK = PhotoCheckResult.OK
NO_CARD = [r for r in PhotoCheckResult if r is not PhotoCheckResult.ID_OR_CARD]


def data_url(raw: bytes = THUMB, prefix: str = THUMBNAIL_PREFIX) -> str:
    return prefix + base64.b64encode(raw).decode()


def signer(clock: FakeClock | None = None, key: bytes = b"k" * 32) -> TokenSigner:
    return TokenSigner({"k1": key}, "k1", clock=clock or FakeClock())


def tampered(token: str) -> str:
    version, key_id, body, signature = token.split(".")
    flipped = ("A" if body[10] != "A" else "B").join((body[:10], body[11:]))
    return f"{version}.{key_id}.{flipped}.{signature}"


@pytest.mark.parametrize("result", list(PhotoCheckResult))
def test_check_token_returns_the_recorded_result(result: PhotoCheckResult) -> None:
    tokens = signer()
    token = issue_check_token(tokens, "u1", PHOTO, result)
    assert open_check_token(tokens, token, "u1", PHOTO) is result


def test_check_token_expires_after_fifteen_minutes() -> None:
    clock = FakeClock()
    tokens = signer(clock)
    token = issue_check_token(tokens, "u1", PHOTO, OK)
    clock.advance(15 * 60 * 1000 - 1)
    open_check_token(tokens, token, "u1", PHOTO)
    clock.advance(1)
    with pytest.raises(InvalidPhotoTokenError, match="photo token expired"):
        open_check_token(tokens, token, "u1", PHOTO)


def test_check_token_is_bound_to_user_and_photo() -> None:
    tokens = signer()
    token = issue_check_token(tokens, "u1", PHOTO, OK)
    with pytest.raises(InvalidPhotoTokenError, match="photo token user"):
        open_check_token(tokens, token, "u2", PHOTO)
    with pytest.raises(InvalidPhotoTokenError, match="photo token image"):
        open_check_token(tokens, token, "u1", PHOTO + b"x")


@pytest.mark.parametrize("result", NO_CARD)
def test_approval_is_accepted_for_the_exact_thumbnail(result: PhotoCheckResult) -> None:
    tokens = signer()
    verify_approval(tokens, issue_approval_token(tokens, "u1", THUMB, result), "u1", data_url())


def test_approval_expires_after_thirty_minutes() -> None:
    clock = FakeClock()
    tokens = signer(clock)
    token = issue_approval_token(tokens, "u1", THUMB, OK)
    clock.advance(30 * 60 * 1000 - 1)
    verify_approval(tokens, token, "u1", data_url())
    clock.advance(1)
    with pytest.raises(InvalidPhotoTokenError, match="photo token expired"):
        verify_approval(tokens, token, "u1", data_url())


def test_approval_is_bound_to_user_and_thumbnail() -> None:
    tokens = signer()
    token = issue_approval_token(tokens, "u1", THUMB, OK)
    with pytest.raises(InvalidPhotoTokenError, match="photo token user"):
        verify_approval(tokens, token, "u2", data_url())
    with pytest.raises(InvalidPhotoTokenError, match="photo token image"):
        verify_approval(tokens, token, "u1", data_url(THUMB + b"x"))


def test_id_or_card_is_never_approved() -> None:
    tokens = signer()
    with pytest.raises(ValueError, match="never approved"):
        issue_approval_token(tokens, "u1", THUMB, PhotoCheckResult.ID_OR_CARD)
    # Even a correctly signed token that says so is refused.
    real = tokens.verify(issue_approval_token(tokens, "u1", THUMB, OK), TokenPurpose.PHOTO_APPROVAL)
    forged = tokens.sign(
        TokenPurpose.PHOTO_APPROVAL, 60, {**real.data, "checkResult": "id_or_card"}
    )
    with pytest.raises(InvalidPhotoTokenError, match="photo token result"):
        verify_approval(tokens, forged, "u1", data_url())


@pytest.mark.parametrize(
    "url",
    [
        data_url(prefix="data:image/png;base64,"),  # right bytes, wrong type
        THUMBNAIL_PREFIX,
        THUMBNAIL_PREFIX + "not base64!",
        THUMBNAIL_PREFIX + "é",
        data_url() + "\n",
        data_url(b"\xff").replace("/w==", "/x=="),  # same byte, other spelling
    ],
)
def test_malformed_thumbnails_are_refused(url: str) -> None:
    tokens = signer()
    for raw in (THUMB, b"\xff"):
        with pytest.raises(InvalidPhotoTokenError, match="thumbnail format"):
            verify_approval(tokens, issue_approval_token(tokens, "u1", raw, OK), "u1", url)


def test_tampered_and_foreign_key_tokens_are_refused() -> None:
    tokens, other = signer(), signer(key=b"x" * 32)
    for check in (
        tampered(issue_check_token(tokens, "u1", PHOTO, OK)),
        issue_check_token(other, "u1", PHOTO, OK),
    ):
        with pytest.raises(InvalidPhotoTokenError, match="bad_signature"):
            open_check_token(tokens, check, "u1", PHOTO)
    for approval in (
        tampered(issue_approval_token(tokens, "u1", THUMB, OK)),
        issue_approval_token(other, "u1", THUMB, OK),
    ):
        with pytest.raises(InvalidPhotoTokenError, match="bad_signature"):
            verify_approval(tokens, approval, "u1", data_url())


def test_tokens_of_other_kinds_are_refused() -> None:
    tokens = signer()
    check = issue_check_token(tokens, "u1", THUMB, OK)
    approval = issue_approval_token(tokens, "u1", THUMB, OK)
    ticket = issue_logout_ticket(tokens, "u1")
    for token in (check, ticket, None, "", "garbage"):
        with pytest.raises(InvalidPhotoTokenError, match="photo token"):
            verify_approval(tokens, token, "u1", data_url())
    for token in (approval, ticket, None):
        with pytest.raises(InvalidPhotoTokenError, match="photo token"):
            open_check_token(tokens, token, "u1", THUMB)


@pytest.mark.parametrize(
    "change", [{"extra": 1}, {"uid": 7}, {"origSha256": None}, {"result": "fine"}, {"result": 1}]
)
def test_check_token_with_unexpected_contents_is_refused(change: dict[str, object]) -> None:
    """Only a server fault could sign these; they are refused all the same."""
    tokens = signer()
    real = tokens.verify(issue_check_token(tokens, "u1", PHOTO, OK), TokenPurpose.PHOTO_CHECK)
    token = tokens.sign(TokenPurpose.PHOTO_CHECK, 60, {**real.data, **change})
    with pytest.raises(InvalidPhotoTokenError, match="photo token"):
        open_check_token(tokens, token, "u1", PHOTO)


@pytest.mark.parametrize(
    "change",
    [{"extra": 1}, {"uid": 7}, {"thumbSha256": None}, {"checkResult": "fine"}, {"checkResult": 1}],
)
def test_approval_with_unexpected_contents_is_refused(change: dict[str, object]) -> None:
    tokens = signer()
    issued = issue_approval_token(tokens, "u1", THUMB, OK)
    real = tokens.verify(issued, TokenPurpose.PHOTO_APPROVAL)
    token = tokens.sign(TokenPurpose.PHOTO_APPROVAL, 60, {**real.data, **change})
    with pytest.raises(InvalidPhotoTokenError, match="photo token"):
        verify_approval(tokens, token, "u1", data_url())


def test_tokens_and_messages_hold_no_image_data() -> None:
    tokens = signer()
    token = issue_approval_token(tokens, "u1", THUMB, OK)
    data = tokens.verify(token, TokenPurpose.PHOTO_APPROVAL).data
    assert set(data) == {"uid", "thumbSha256", "checkResult"}
    with pytest.raises(InvalidPhotoTokenError) as info:
        verify_approval(signer(key=b"x" * 32), token, "u1", data_url())
    assert token not in str(info.value)
    assert info.value.__cause__ is None
