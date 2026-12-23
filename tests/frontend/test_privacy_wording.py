"""The privacy page states only what this version does (docs/privacy.md section 8)."""

import json
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_frontend.views.privacy import (
    ACCOUNT_LIMITS,
    CLOUD_RULES,
    DELETE_DONE,
    DELETE_TEXT,
    DELETE_TICKET_STATE,
    DELETE_WORD_KEY,
    DETECTION_TEXT,
    EXPORT_STATE,
    EXPORT_TEXT,
    NEVER_SENT,
    PHOTO_FLOW,
    SAFEGUARDS,
    SIGN_IN_FOR_DATA,
)
from tests.frontend.fake_backend import FakeBackend, auth_links, error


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
    _, title, text = PHOTO_FLOW[3]
    assert title == "Approved thumbnail"
    assert "the areas you chose blurred" in text
    assert "signed" not in text


def test_the_page_says_what_the_cloud_may_and_never_gets() -> None:
    assert "only when you press a button that says so, or tick the box" in CLOUD_RULES
    assert "only for that one request" in CLOUD_RULES
    assert "Google may use what a free Gemini plan receives" in CLOUD_RULES
    for kept in ("original photos", "private details", "claim answers", "email address"):
        assert kept in NEVER_SENT


def test_object_detection_is_described_as_local_and_advisory() -> None:
    assert "never in the cloud" in DETECTION_TEXT
    assert "never decides a category, a match or who owns an item" in DETECTION_TEXT
    assert "people are never listed" in DETECTION_TEXT


@pytest.mark.usefixtures("backend")
def test_account_deletion_and_export_are_offered() -> None:
    """Owner decision Q2, option (c): both exist now (amendment AD1)."""
    assert "download a copy of your data or delete your whole account" in ACCOUNT_LIMITS
    assert "delete your own posts" in ACCOUNT_LIMITS
    assert "not available" not in ACCOUNT_LIMITS
    assert ACCOUNT_LIMITS in page_text()


def test_the_deletion_warning_says_what_happens() -> None:
    for words in (
        "cannot be undone",
        "stay for them, without your name",
        "Deleted account",
        "signed out everywhere",
        "Download your data first",
    ):
        assert words in DELETE_TEXT
    assert "Other people's messages are not included" in EXPORT_TEXT


@pytest.mark.usefixtures("backend")
def test_the_page_shows_the_corrected_wording() -> None:
    text = page_text()
    assert "IDs and cards blocked" not in text
    assert "small blurred thumbnail" not in text
    assert "ID and card photos" in text


# --- Your data: export and deletion (amendment AD1) ---------------------------------------


def data_page() -> AppTest:
    at = AppTest.from_function(_render, default_timeout=30).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def labelled(at: AppTest, label: str) -> Any:
    return next(b for b in at.button if b.label == label)


def test_guests_are_asked_to_sign_in_for_their_data(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeBackend()
    monkeypatch.setattr(session, "client_factory", fake.factory)
    monkeypatch.setattr(session, "session_token", lambda: None)
    at = data_page()
    assert SIGN_IN_FOR_DATA in " ".join(h.proto.body for h in at.get("html"))
    assert [b.label for b in at.button if b.label == "Delete my account"] == []


def test_export_prepares_a_json_download(backend: FakeBackend) -> None:
    at = data_page()
    assert at.get("download_button") == []
    labelled(at, "Prepare my data").click().run()
    assert not at.exception
    (download,) = at.get("download_button")
    assert download.proto.label == "Download my data (JSON)"
    assert backend.last("GET", "/me/export").method == "GET"
    prepared = json.loads(at.session_state[EXPORT_STATE])
    assert prepared["format"] == "findback-account-export"
    assert prepared["profile"]["displayName"] == "Prof Demo"


def test_deletion_stays_disabled_until_the_word_is_typed(backend: FakeBackend) -> None:
    at = data_page()
    assert labelled(at, "Delete my account").disabled
    for wrong in ("delete", "DELET", "yes"):
        at.text_input(key=DELETE_WORD_KEY).input(wrong).run()
        assert labelled(at, "Delete my account").disabled
    assert not backend.deleted_account
    assert [r for r in backend.requests if r.url.path.endswith("/me/delete")] == []


def test_deletion_after_the_word_ends_with_the_sign_out_link(backend: FakeBackend) -> None:
    at = data_page()
    at.text_input(key=DELETE_WORD_KEY).input("DELETE").run()
    labelled(at, "Delete my account").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert backend.deleted_account
    assert json.loads(backend.last("POST", "/me/delete").content) == {"confirmation": "DELETE"}
    assert DELETE_DONE in [s.value for s in at.success]
    links = auth_links(at)
    assert any("logout/complete?ticket=ticket-del" in link for link in links), links
    assert [b.label for b in at.button if b.label == "Delete my account"] == []


def test_a_refused_deletion_is_shown_and_nothing_is_claimed(backend: FakeBackend) -> None:
    backend.fail["POST /me/delete"] = error(503, "temporarily_unavailable")
    at = data_page()
    at.text_input(key=DELETE_WORD_KEY).input("DELETE").run()
    labelled(at, "Delete my account").click().run()
    assert at.error
    assert DELETE_DONE not in [s.value for s in at.success]
    assert DELETE_TICKET_STATE not in at.session_state


def test_a_failed_export_is_shown(backend: FakeBackend) -> None:
    backend.fail["GET /me/export"] = error(503, "temporarily_unavailable")
    at = data_page()
    labelled(at, "Prepare my data").click().run()
    assert at.error
    assert at.get("download_button") == []
