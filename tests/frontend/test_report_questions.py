"""Suggested ownership questions on the report page (``POST /ai/ownership-questions``)."""

import json
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_contracts.ai import OwnershipQuestionsResponse
from findback_contracts.enums import InferenceSource, ItemType
from findback_contracts.limits import QUESTIONS_MAX
from findback_frontend.presentation import merge_questions, suggestion_caption
from findback_frontend.views.report import (
    CATEGORY_KEY,
    KIND_KEY,
    QUESTIONS_KEY,
    SUGGESTED_STATE,
)
from tests.frontend.fake_backend import FakeBackend, error, published

TIMEOUT = 30
SUGGEST = "Suggest ownership questions"
PUBLISH = "Publish report"
STATIC = [
    "What sticker, scratch, or unique mark is on the item?",
    "What exact item or note was inside it?",
]
PRIVATE_DETAILS = "Initials M.K. on the handle"


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    fake = FakeBackend()
    monkeypatch.setattr(session, "client_factory", fake.factory)
    monkeypatch.setattr(session, "session_token", lambda: "session-1")
    return fake


def report(kind: ItemType = ItemType.FOUND) -> AppTest:
    """The report page of someone who found something: only they ask questions."""

    def script() -> None:
        from findback_frontend.views import report

        report.render()

    return choose(AppTest.from_function(script, default_timeout=TIMEOUT).run(), kind)


def choose(at: AppTest, kind: ItemType) -> AppTest:
    return at.radio(key=KIND_KEY).set_value(kind).run()


def fill(at: AppTest, title: str = "Red umbrella", questions: str | None = None) -> AppTest:
    labels = {"Title": title, "Colour": "Red", "Location": "Library entrance"}
    for field in at.text_input:
        field.set_value(labels.get(field.label, ""))
    at.selectbox(key=CATEGORY_KEY).set_value("other")
    at.text_area[0].set_value("Red folding umbrella.")
    at.text_area[1].set_value(PRIVATE_DETAILS)
    if questions is not None:
        questions_box(at).set_value(questions)
    return at


def questions_box(at: AppTest) -> Any:
    return at.text_area(key=QUESTIONS_KEY)


def press(at: AppTest, label: str) -> AppTest:
    next(b for b in at.button if b.label == label).click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def sent_body(backend: FakeBackend, path: str) -> dict[str, Any]:
    body: dict[str, Any] = json.loads(backend.last("POST", path).content)
    return body


# --- API client ----------------------------------------------------------------------------


def test_the_client_sends_only_the_public_title_and_description(backend: FakeBackend) -> None:
    result = backend.client("session-1").ownership_questions("Red umbrella", "Folding.")
    assert result.questions == STATIC
    assert result.source is None
    request = backend.last("POST", "/ai/ownership-questions")
    assert json.loads(request.content) == {"title": "Red umbrella", "description": "Folding."}
    assert request.headers["authorization"] == "Bearer session-1"


def test_the_client_reads_a_local_ai_answer(backend: FakeBackend) -> None:
    backend.suggestions = {
        "questions": ["What is engraved?"],
        "source": "LOCAL_SERVER",
        "model": "local-model",
        "latencyMs": 812,
    }
    result = backend.client("session-1").ownership_questions("Red umbrella", "")
    assert (result.source, result.model, result.latency_ms) == (
        InferenceSource.LOCAL_SERVER,
        "local-model",
        812,
    )


def test_the_client_refuses_an_invalid_title_before_sending(backend: FakeBackend) -> None:
    with pytest.raises(ValueError, match="title"):
        backend.client("session-1").ownership_questions("ab", "")
    assert backend.requests == []


# --- Presentation --------------------------------------------------------------------------


def test_merging_keeps_the_users_questions_first_without_repeats() -> None:
    merged = merge_questions(
        ["  My own?  ", "", "what is INSIDE?"], ["What is inside?", "New one?"]
    )
    assert merged == ["My own?", "what is INSIDE?", "New one?"]


def test_merging_never_exceeds_the_question_limit() -> None:
    merged = merge_questions([f"Mine {n}?" for n in range(4)], [f"New {n}?" for n in range(4)])
    assert len(merged) == QUESTIONS_MAX
    assert merged[-1] == "New 0?"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (None, "Example questions (no AI answered). Adapt them to your item."),
        (InferenceSource.LOCAL_SERVER, "Processed on the FindBack server (local AI)."),
        (InferenceSource.CLOUD_GEMINI, "Processed in the cloud by Google Gemini."),
    ],
)
def test_the_caption_names_the_source(source: InferenceSource | None, expected: str) -> None:
    result = OwnershipQuestionsResponse(questions=["Q?"], source=source)
    assert suggestion_caption(result).startswith(expected)


# --- Report page ---------------------------------------------------------------------------


def test_suggestions_are_shown_and_added_to_the_editable_questions(backend: FakeBackend) -> None:
    at = press(fill(report()), SUGGEST)
    assert questions_box(at).value == "\n".join(STATIC)
    captions = [c.value for c in at.caption]
    assert "Example questions (no AI answered). Adapt them to your item." in captions
    assert [t.value for t in at.text if t.value.startswith("• ")] == [f"• {q}" for q in STATIC]
    assert not [r for r in backend.requests if r.url.path.endswith("/items")]  # not published


def test_suggestions_never_send_the_private_details(backend: FakeBackend) -> None:
    press(fill(report()), SUGGEST)
    body = sent_body(backend, "/ai/ownership-questions")
    assert body == {"title": "Red umbrella", "description": "Red folding umbrella."}
    assert PRIVATE_DETAILS not in json.dumps(body)


def test_the_users_own_questions_stay_first(backend: FakeBackend) -> None:
    del backend
    at = press(fill(report(), questions="Which keychain is attached?"), SUGGEST)
    assert questions_box(at).value.splitlines() == ["Which keychain is attached?", *STATIC]


def test_a_local_ai_answer_is_labelled_as_such(backend: FakeBackend) -> None:
    backend.suggestions = {"questions": ["What is engraved?"], "source": "LOCAL_SERVER"}
    at = press(fill(report()), SUGGEST)
    assert any(c.value.startswith("Processed on the FindBack server") for c in at.caption)


def test_a_suggestion_is_shown_as_plain_text(backend: FakeBackend) -> None:
    backend.suggestions = {"questions": ["<b>Bold</b> [link](http://x.example)?"]}
    at = press(fill(report()), SUGGEST)
    assert "• <b>Bold</b> [link](http://x.example)?" in [t.value for t in at.text]


def test_suggestions_need_a_title_first(backend: FakeBackend) -> None:
    at = press(fill(report(), title=""), SUGGEST)
    assert [w.value for w in at.warning] == [
        "Add a title of 3 to 120 characters first, then ask for suggestions."
    ]
    assert not [r for r in backend.requests if r.url.path.endswith("/ownership-questions")]


@pytest.mark.parametrize(
    "failure", [error(429, "rate_limited"), error(503, "temporarily_unavailable")]
)
def test_a_failed_suggestion_keeps_the_form(backend: FakeBackend, failure: Any) -> None:
    backend.fail["POST /ai/ownership-questions"] = failure
    at = press(fill(report(), questions="Which keychain is attached?"), SUGGEST)
    assert at.error
    assert questions_box(at).value == "Which keychain is attached?"
    assert [b.label for b in at.button if b.label == PUBLISH]


def test_edited_questions_are_published(backend: FakeBackend) -> None:
    at = press(fill(report()), SUGGEST)
    questions_box(at).set_value(f"{STATIC[0]}\nWhat colour is the strap?")  # one removed, one new
    at = press(at, PUBLISH)
    assert published(at)
    assert sent_body(backend, "/items")["questions"] == [STATIC[0], "What colour is the strap?"]
    assert SUGGESTED_STATE not in at.session_state
    at = choose(press(at, "Report another item"), ItemType.FOUND)
    assert questions_box(at).value == ""  # a new report starts empty


def test_someone_who_lost_an_item_is_not_asked_for_questions(backend: FakeBackend) -> None:
    """Owner's request (2026-12-23): the finder asks. A lost post cannot be claimed."""
    at = report()
    questions_box(at).set_value("What is on the strap?")
    at = choose(at, ItemType.LOST)
    assert QUESTIONS_KEY not in [t.key for t in at.text_area]
    assert SUGGEST not in [b.label for b in at.button]
    assert "Ownership questions" not in "".join(e.proto.body for e in at.get("html"))
    at = press(fill(at), PUBLISH)
    assert published(at)
    body = sent_body(backend, "/items")
    assert (body["type"], body["questions"]) == ("lost", [])


def test_a_report_without_questions_still_publishes(backend: FakeBackend) -> None:
    at = press(fill(report()), PUBLISH)
    assert published(at)
    assert sent_body(backend, "/items")["questions"] == []


def test_an_invalid_question_is_explained_and_not_sent(backend: FakeBackend) -> None:
    at = press(fill(report(), questions="ab"), PUBLISH)
    assert at.error
    assert not [r for r in backend.requests if r.url.path.endswith("/items")]
