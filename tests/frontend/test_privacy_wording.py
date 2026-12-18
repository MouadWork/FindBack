"""The privacy page states only what this version does (docs/privacy.md section 8)."""

import pytest
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_frontend.views.privacy import ACCOUNT_LIMITS, AI_FEATURES, PHOTO_FLOW, SAFEGUARDS
from tests.frontend.fake_backend import FakeBackend


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    fake = FakeBackend()
    monkeypatch.setattr(session, "client_factory", fake.factory)
    monkeypatch.setattr(session, "session_token", lambda: "session-1")
    return fake


def _render() -> None:
    from findback_frontend.views import privacy

    privacy.render()


def page_text() -> str:
    at = AppTest.from_function(_render, default_timeout=30).run()
    assert not at.exception
    parts = [h.proto.body for h in at.get("html")] + [m.value for m in at.markdown]
    return " ".join(parts + [w.value for w in at.warning] + [i.value for i in at.info])


def test_id_and_card_blocking_is_not_claimed_unconditionally() -> None:
    _, title, text = SAFEGUARDS[0]
    assert title == "ID and card photos"
    assert text.startswith("Blocked when the automatic check runs.")
    assert "please review" in text


def test_the_thumbnail_is_not_called_blurred_or_signed() -> None:
    _, _, title, text = PHOTO_FLOW[3]
    assert title == "Approved thumbnail"
    assert "the areas you chose blurred" in text
    assert "signed" not in text


def test_cloud_matching_and_describe_are_disclosed() -> None:
    assert "**Cloud AI only when you tick it.**" in AI_FEATURES
    assert "Public item details (for matching) or the approved thumbnail" in AI_FEATURES
    assert "only if Gemini is switched on and you tick" in AI_FEATURES
    assert "for that one check or suggestion" in AI_FEATURES


def test_object_detection_is_described_as_local_and_advisory() -> None:
    assert "**Object detection**" in AI_FEATURES
    assert "never in the cloud" in AI_FEATURES
    assert "people are never listed" in AI_FEATURES


@pytest.mark.usefixtures("backend")
def test_missing_account_deletion_and_export_are_stated_not_promised() -> None:
    """Browser review (2026-12-17): the page was silent on it (owner decision Q2)."""
    assert "Deleting your whole account or downloading a copy of your data is not available" in (
        ACCOUNT_LIMITS
    )
    assert "delete your own posts" in ACCOUNT_LIMITS
    assert ACCOUNT_LIMITS in page_text()


@pytest.mark.usefixtures("backend")
def test_the_page_shows_the_corrected_wording() -> None:
    text = page_text()
    assert "IDs and cards blocked" not in text
    assert "small blurred thumbnail" not in text
    assert "ID and card photos" in text
