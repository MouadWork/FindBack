"""Each page offers an AI feature only as the server says it works (``ui.ai_help``)."""

import json
from html import unescape
from typing import Any

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_contracts.enums import ItemType
from findback_frontend.ui import photo_tools
from findback_frontend.ui.ai_help import GEMINI_TERMS, LIMIT_TEXT
from findback_frontend.views import browse, chats, matches, report
from tests.frontend.fake_backend import FakeBackend, chat, item
from tests.frontend.test_pages import JPEG, Upload

OFF = {
    "serverTextAi": False,
    "serverPhotoAi": False,
    "cloudAi": False,
    "cloudLimitReached": False,
    "detection": False,
}
CLOUD = OFF | {"cloudAi": True}
SERVER = OFF | {"serverTextAi": True, "serverPhotoAi": True}
BOTH = SERVER | {"cloudAi": True}
LIMIT = CLOUD | {"cloudLimitReached": True}
GEMINI = "Google Gemini</span>"  # the status label on the privacy page


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    own = item("a", title="Black backpack", isOwner=True)
    fake = FakeBackend(items=[own, item("b", type="found")])
    fake.chats = [chat("b_u2")]
    monkeypatch.setattr(session, "client_factory", fake.factory)
    monkeypatch.setattr(session, "session_token", lambda: "session-1")
    monkeypatch.setattr(st, "file_uploader", lambda *_args, **_kwargs: Upload(JPEG))
    monkeypatch.setattr(photo_tools, "_picker", lambda **_arguments: {"choice": None})
    return fake


def page(name: str, **query: str) -> AppTest:
    def script(module: str) -> None:
        import importlib

        importlib.import_module(module).render()

    views = f"findback_frontend.views.{name}"
    at = AppTest.from_function(script, args=(views,), default_timeout=30)
    for key, value in query.items():
        at.query_params[key] = value
    return ok(at.run())


def ok(at: AppTest) -> AppTest:
    assert not at.exception, [e.value for e in at.exception]
    return at


def button(at: AppTest, label: str) -> Any:
    return next(b for b in at.button if b.label == label)


def press(at: AppTest, label: str) -> AppTest:
    button(at, label).click()
    return ok(at.run())


def captions(at: AppTest) -> str:
    return " ".join(c.value for c in at.caption)


def boxes(at: AppTest) -> list[str]:
    return [c.label for c in at.checkbox]


def html(at: AppTest) -> str:
    return "".join(h.proto.body for h in at.get("html"))


def shown(at: AppTest) -> str:
    return " ".join([captions(at), unescape(html(at)), *(i.value for i in at.info)])


def sent(backend: FakeBackend, path: str) -> dict[str, Any]:
    body: dict[str, Any] = json.loads(backend.last("POST", path).content)
    return body


def approved() -> AppTest:
    at = press(page("report"), "Check this photo")
    next(c for c in at.checkbox if c.label.startswith("I reviewed")).check()
    return press(ok(at.run()), "Approve photo")


# --- matching --------------------------------------------------------------------------


def test_with_only_the_cloud_the_match_button_is_the_consent(backend: FakeBackend) -> None:
    backend.ai = CLOUD
    at = ok(page("matches").selectbox[0].select_index(0).run())
    assert matches.MATCH_CLOUD in shown(at)
    assert matches.CONSENT_LABEL not in boxes(at)


@pytest.mark.parametrize(("ai", "text"), [(OFF, matches.MATCH_OFF), (LIMIT, LIMIT_TEXT)])
def test_without_an_ai_the_comparison_stays(
    backend: FakeBackend, ai: dict[str, bool], text: str
) -> None:
    backend.ai = ai
    at = ok(page("matches").selectbox[0].select_index(0).run())
    assert text in shown(at)
    assert matches.CONSENT_LABEL not in boxes(at)


# --- smart search ----------------------------------------------------------------------


@pytest.mark.parametrize(("ai", "consent"), [(CLOUD, True), (SERVER, False), (OFF, False)])
def test_smart_search_consent_follows_what_the_page_said(
    backend: FakeBackend, ai: dict[str, bool], consent: bool
) -> None:
    backend.ai = ai
    at = page("browse")
    assert (browse.SEARCH_CLOUD in shown(at)) is consent
    assert (browse.SEARCH_BASIC in shown(at)) is (ai == OFF)
    assert browse.CONSENT_LABEL not in boxes(at)
    at.text_input(key=browse.QUERY_KEY).input("red keys")
    press(ok(at.run()), browse.SMART_LABEL)
    assert sent(backend, "/search/intent")["cloudConsent"] is consent


def test_smart_search_asks_when_the_server_has_both(backend: FakeBackend) -> None:
    backend.ai = BOTH
    assert browse.CONSENT_LABEL in boxes(page("browse"))


def test_an_arabic_search_without_a_cloud_never_points_at_a_missing_box(
    backend: FakeBackend,
) -> None:
    backend.ai = OFF
    at = page("browse")
    at.text_input(key=browse.QUERY_KEY).input("مفاتيح حمراء")
    at = press(ok(at.run()), browse.SMART_LABEL)
    assert not at.warning
    assert [i.value for i in at.info] == [browse.NO_CLOUD_FOR_ARABIC]


# --- photo suggestions and questions ---------------------------------------------------


@pytest.mark.parametrize(("ai", "consent"), [(CLOUD, True), (SERVER, False)])
def test_photo_suggestions_say_where_the_photo_goes(
    backend: FakeBackend, ai: dict[str, bool], consent: bool
) -> None:
    backend.ai = ai
    at = approved()
    assert (report.DESCRIBE_CLOUD if consent else report.DESCRIBE_SERVER) in shown(at)
    assert report.DESCRIBE_CONSENT not in boxes(at)
    press(at, report.DESCRIBE)
    assert sent(backend, "/photos/describe")["cloudConsent"] is consent


@pytest.mark.parametrize(("ai", "text"), [(OFF, report.DESCRIBE_OFF), (LIMIT, LIMIT_TEXT)])
def test_without_a_photo_ai_there_is_an_explanation_instead_of_a_button(
    backend: FakeBackend, ai: dict[str, bool], text: str
) -> None:
    backend.ai = ai
    at = approved()
    assert text in shown(at)
    assert report.DESCRIBE not in [b.label for b in at.button]
    assert "Publish report" in [b.label for b in at.button]


@pytest.mark.parametrize(("ai", "consent"), [(CLOUD, True), (OFF, False)])
def test_ownership_questions_go_to_the_cloud_only_when_announced(
    backend: FakeBackend, ai: dict[str, bool], consent: bool
) -> None:
    backend.ai = ai
    at = page("report")
    at = ok(at.radio(key=report.KIND_KEY).set_value(ItemType.FOUND).run())  # only a finder asks
    assert (report.QUESTIONS_CLOUD in shown(at)) is consent
    at.text_input(key=report.TITLE_KEY).set_value("Black backpack")
    press(at, "Suggest ownership questions")
    assert sent(backend, "/ai/ownership-questions").get("cloudConsent", False) is consent


# --- chat safety check -----------------------------------------------------------------


def test_the_chat_check_asks_the_cloud_only_when_the_box_is_ticked(backend: FakeBackend) -> None:
    backend.ai = CLOUD
    at = press(page("chats", id="b_u2"), "Check for scam signs")
    request = backend.last("POST", "/chats/b_u2/scam-check")
    assert not request.content or json.loads(request.content).get("cloudConsent") is False
    next(c for c in at.checkbox if c.label == chats.SCAM_CONSENT).check()
    press(at, "Check for scam signs")
    assert sent(backend, "/chats/b_u2/scam-check") == {"cloudConsent": True}


def test_the_chat_check_offers_no_cloud_box_without_a_cloud(backend: FakeBackend) -> None:
    backend.ai = OFF
    assert chats.SCAM_CONSENT not in boxes(page("chats", id="b_u2"))


# --- privacy page ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ai", "present", "absent"),
    [
        (OFF, ["Not available now", "On, without AI"], [GEMINI]),
        (CLOUD, [GEMINI], ["On, without AI"]),
        (LIMIT, ["On, without AI"], [GEMINI]),
        (SERVER | {"detection": True}, [], ["Not available now", GEMINI]),
        (None, ["Status not known"], ["Not available now", GEMINI]),
    ],
)
def test_the_privacy_page_shows_the_state_the_server_reported(
    backend: FakeBackend, ai: dict[str, bool] | None, present: list[str], absent: list[str]
) -> None:
    backend.ai = ai
    text = html(page("privacy"))
    assert GEMINI_TERMS in text
    assert [t for t in present if t not in text] == []
    assert [t for t in absent if t in text] == []
