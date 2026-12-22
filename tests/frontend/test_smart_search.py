"""Smart search on Browse (R3): ``POST /search/intent`` with explicit cloud consent.

Without the consent box the search text never leaves the FindBack server; the box
allows one search to reach the cloud AI. Arabic script without consent is refused by
the server, and the page explains how to go on instead of failing.
"""

import json
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_contracts.enums import InferenceSource, ItemCategory
from findback_contracts.search import SearchIntentResponse
from findback_frontend.presentation import (
    CATEGORY_LABELS,
    CONSENT_REQUIRED_TEXT,
    KEYWORD_PARSER_LABEL,
    smart_search_caption,
)
from findback_frontend.views.browse import (
    CONSENT_LABEL,
    FALLBACK_SUFFIX,
    QUERY_KEY,
    SMART_LABEL,
    SMART_STATE,
)
from tests.frontend.fake_backend import FakeBackend, error, item

TIMEOUT = 30
ARABIC = "مفاتيح حمراء"  # "red keys"


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    fake = FakeBackend(
        items=[
            item("a", title="Black earbuds", type="lost", category="electronics"),
            item("b", title="Red keys", type="found"),
        ]
    )
    monkeypatch.setattr(session, "client_factory", fake.factory)
    return fake


def browse() -> AppTest:
    def script() -> None:
        from findback_frontend.views import browse

        browse.render()

    return AppTest.from_function(script, default_timeout=TIMEOUT).run()


def ok(at: AppTest) -> AppTest:
    assert not at.exception, [e.value for e in at.exception]
    return at


def search(at: AppTest, query: str, *, consent: bool = False) -> AppTest:
    at.text_input(key=QUERY_KEY).input(query)
    if consent:
        next(c for c in at.checkbox if c.label == CONSENT_LABEL).check()
    at.run()
    next(b for b in at.button if b.label == SMART_LABEL).click()
    return ok(at.run())


def intent_body(backend: FakeBackend) -> dict[str, Any]:
    body: dict[str, Any] = json.loads(backend.last("POST", "/search/intent").content)
    return body


def intent_calls(backend: FakeBackend) -> int:
    return len([r for r in backend.requests if r.url.path.endswith("/search/intent")])


# --- API client ----------------------------------------------------------------------------


def test_consent_is_sent_only_when_given(backend: FakeBackend) -> None:
    with backend.client() as api:
        api.search_intent("red keys")
        assert intent_body(backend) == {"query": "red keys", "cloudConsent": False}
        api.search_intent("red keys", cloud_consent=True)
        assert intent_body(backend) == {"query": "red keys", "cloudConsent": True}


def test_smart_search_is_public_like_the_route(backend: FakeBackend) -> None:
    with backend.client() as api:  # no session
        assert api.search_intent("red keys").category is ItemCategory.KEYS
    assert "authorization" not in backend.last("POST", "/search/intent").headers


# --- the page ------------------------------------------------------------------------------


def test_the_button_needs_a_search_text(backend: FakeBackend) -> None:
    at = ok(browse())
    assert next(b for b in at.button if b.label == SMART_LABEL).disabled
    assert not next(c for c in at.checkbox if c.label == CONSENT_LABEL).value
    assert intent_calls(backend) == 0


def test_typing_alone_never_calls_smart_search(backend: FakeBackend) -> None:
    at = browse()
    at.text_input(key=QUERY_KEY).input("red keys")
    ok(at.run())
    assert intent_calls(backend) == 0


def test_smart_search_without_consent_stays_on_the_server(backend: FakeBackend) -> None:
    at = search(browse(), "red keys")
    assert intent_body(backend) == {"query": "red keys", "cloudConsent": False}
    params = backend.last("GET", "/items").url.params
    assert params.get_list("keywords") == ["red"]
    assert params["category"] == "keys"
    assert at.selectbox[0].value == CATEGORY_LABELS[ItemCategory.KEYS]
    assert f"Smart search: {KEYWORD_PARSER_LABEL}. Matched keywords: red" in [
        t.value for t in at.text
    ]


def test_the_consent_box_allows_this_search_to_reach_the_cloud(backend: FakeBackend) -> None:
    search(browse(), "red keys", consent=True)
    assert intent_body(backend)["cloudConsent"] is True


def test_arabic_without_consent_explains_what_to_do(backend: FakeBackend) -> None:
    at = search(browse(), ARABIC)
    assert intent_body(backend)["cloudConsent"] is False
    assert [w.value for w in at.warning] == [CONSENT_REQUIRED_TEXT]
    assert SMART_STATE not in at.session_state
    params = backend.last("GET", "/items").url.params
    assert params["queryText"] == ARABIC
    assert "keywords" not in params


def test_arabic_with_consent_is_searched(backend: FakeBackend) -> None:
    at = search(browse(), ARABIC, consent=True)
    assert not at.warning
    assert backend.last("GET", "/items").url.params.get_list("keywords") == ["red"]


def test_a_failed_smart_search_falls_back_to_the_words(backend: FakeBackend) -> None:
    backend.fail["POST /search/intent"] = error(429, "rate_limited")
    at = search(browse(), "red keys")
    [info] = [i.value for i in at.info]
    assert "Too many requests" in info
    assert info.endswith(FALLBACK_SUFFIX)
    params = backend.last("GET", "/items").url.params
    assert params["queryText"] == "red keys"
    assert "keywords" not in params


def test_found_filters_go_into_the_controls_and_stay_editable(backend: FakeBackend) -> None:
    backend.intent = {"keywords": ["umbrella"], "type": "found", "campusArea": "Library"}
    at = search(browse(), "found umbrella library")
    params = backend.last("GET", "/items").url.params
    assert (params["type"], params["campusArea"]) == ("found", "Library")
    at.text_input[1].input("Cafeteria")  # the user overrides what was found
    ok(at.run())
    assert backend.last("GET", "/items").url.params["campusArea"] == "Cafeteria"


def test_a_colour_found_by_smart_search_is_used_as_a_filter(backend: FakeBackend) -> None:
    backend.intent = {"keywords": ["keys"], "color": "red"}
    search(browse(), "red keys")
    assert backend.last("GET", "/items").url.params["color"] == "red"


def test_changing_the_text_forgets_the_smart_search(backend: FakeBackend) -> None:
    at = search(browse(), "red keys")
    at.text_input(key=QUERY_KEY).input("earbuds")
    ok(at.run())
    assert SMART_STATE not in at.session_state
    assert "keywords" not in backend.last("GET", "/items").url.params


def test_keywords_from_a_model_are_shown_as_plain_text(backend: FakeBackend) -> None:
    backend.intent = {"keywords": ["[x](javascript:alert(1))"], "source": "CLOUD_GEMINI"}
    at = search(browse(), "anything", consent=True)
    shown = [t.value for t in at.text]
    assert any("[x](javascript:alert(1))" in line for line in shown)
    assert not any("javascript" in m.value for m in at.markdown)


# --- consent covers one search only (audit finding F1) -------------------------------------


def consent_box(at: AppTest) -> Any:
    return next(c for c in at.checkbox if c.label == CONSENT_LABEL)


def press_smart(at: AppTest) -> AppTest:
    next(b for b in at.button if b.label == SMART_LABEL).click()
    return ok(at.run())


def test_consent_is_withdrawn_after_a_successful_search(backend: FakeBackend) -> None:
    at = search(browse(), "red keys", consent=True)
    assert intent_body(backend)["cloudConsent"] is True
    assert consent_box(at).value is False
    at = press_smart(at)  # the same search again, without ticking the box
    assert intent_body(backend)["cloudConsent"] is False
    assert intent_calls(backend) == 2


@pytest.mark.parametrize(
    ("status", "code"), [(409, "consent_required"), (429, "rate_limited"), (503, "x")]
)
def test_consent_is_withdrawn_after_a_failed_search(
    backend: FakeBackend, status: int, code: str
) -> None:
    backend.fail["POST /search/intent"] = error(status, code)
    at = search(browse(), "red keys", consent=True)
    assert intent_body(backend)["cloudConsent"] is True
    assert consent_box(at).value is False
    del backend.fail["POST /search/intent"]
    press_smart(at)
    assert intent_body(backend)["cloudConsent"] is False


def test_consent_is_withdrawn_when_the_server_is_down(backend: FakeBackend) -> None:
    at = browse()
    at.text_input(key=QUERY_KEY).input("red keys")
    consent_box(at).check()
    at = ok(at.run())
    backend.down = True
    at = press_smart(at)
    assert consent_box(at).value is False
    assert any(FALLBACK_SUFFIX in i.value for i in at.info)


def test_ticking_the_box_again_gives_consent_again(backend: FakeBackend) -> None:
    at = search(browse(), "red keys", consent=True)
    consent_box(at).check()
    at = press_smart(ok(at.run()))
    assert intent_body(backend)["cloudConsent"] is True
    assert consent_box(at).value is False


def test_an_arabic_search_needs_a_fresh_tick_every_time(backend: FakeBackend) -> None:
    at = search(browse(), ARABIC, consent=True)
    assert not at.warning
    at = press_smart(at)  # consent was withdrawn: the server refuses again
    assert [w.value for w in at.warning] == [CONSENT_REQUIRED_TEXT]
    assert intent_body(backend)["cloudConsent"] is False


def test_the_notice_is_shown_once(backend: FakeBackend) -> None:
    at = search(browse(), ARABIC)
    assert at.warning
    at.selectbox[1].select("All")  # any other change redraws the page
    assert not ok(at.run()).warning
    assert intent_calls(backend) == 1


# --- wording --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (None, KEYWORD_PARSER_LABEL),
        (InferenceSource.LOCAL_SERVER, "Processed on the FindBack server (local AI)"),
        (InferenceSource.CLOUD_GEMINI, "Processed in the cloud by Google Gemini"),
    ],
)
def test_the_caption_says_who_read_the_search(
    source: InferenceSource | None, expected: str
) -> None:
    caption = smart_search_caption(SearchIntentResponse(keywords=["a", "b"], source=source))
    assert caption == f"Smart search: {expected}. Matched keywords: a, b"


@pytest.mark.parametrize(
    ("keywords", "start"),
    [(["red", "keys"], "Matched keywords: red, keys. "), ([], "(no AI). ")],
)
def test_the_caption_names_a_colour_filter(keywords: list[str], start: str) -> None:
    """Regression (Chrome, 2026-12-17): the colour filtered the list without being shown."""
    caption = smart_search_caption(SearchIntentResponse(keywords=keywords, color="red"))
    assert start + "Colour filter: red (only items recorded in this colour" in caption
    assert caption.endswith("clear the filters to remove it).")


def test_the_caption_without_keywords() -> None:
    assert smart_search_caption(SearchIntentResponse()) == f"Smart search: {KEYWORD_PARSER_LABEL}."
