"""Claims, the claim form and My posts, rendered by AppTest against the fake backend."""

import datetime
from typing import Any

import pytest
from streamlit.proto.Block_pb2 import Block as BlockProto
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_contracts.enums import ItemCategory, ItemStatus
from findback_contracts.items import ItemPublic
from findback_frontend import routes
from findback_frontend.presentation import (
    answer_problems,
    build_update,
    claim_blocker,
    iso_day,
    question_lines,
    returned_update,
)
from findback_frontend.views import my_posts
from tests.frontend.fake_backend import FakeBackend, auth_links, claim, error, item

TIMEOUT = 30


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    fake = FakeBackend(
        items=[
            item("a", title="Black earbuds", type="lost"),
            item("b", title="Red keys", type="found", questions=["Colour of the keyring?"]),
            item("c", title="Old umbrella", type="found", status="returned"),
        ],
        mine=["a"],
    )
    monkeypatch.setattr(session, "client_factory", fake.factory)
    return fake


@pytest.fixture
def signed_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session, "session_token", lambda: "session-1")


def view(name: str, **query: str) -> AppTest:
    def script(module: str) -> None:
        import importlib

        importlib.import_module(module).render()

    at = AppTest.from_function(
        script, args=(f"findback_frontend.views.{name}",), default_timeout=TIMEOUT
    )
    for key, value in query.items():
        at.query_params[key] = value
    return at.run()


def ok(at: AppTest) -> AppTest:
    assert not at.exception, [e.value for e in at.exception]
    return at


def button(at: AppTest, label: str, key: str | None = None) -> Any:
    return next(b for b in at.button if b.label == label and (key is None or b.key == key))


def words(at: AppTest) -> str:
    parts = [e.value for e in at.text] + [e.value for e in at.caption]
    parts += [e.value for e in at.success] + [e.value for e in at.error]
    parts += [e.value for e in at.warning]
    parts += [e.proto.body for e in at.get("html")]
    return "\n".join(str(p) for p in parts)


# --- presentation helpers --------------------------------------------------------------


def public(**fields: Any) -> ItemPublic:
    return ItemPublic.model_validate(item("x", **fields))


@pytest.mark.parametrize(
    ("fields", "signed", "own", "claimed", "reason"),
    [
        ({"type": "lost"}, True, set(), set(), "Only found items"),
        ({"type": "found", "status": "returned"}, True, set(), set(), "already been returned"),
        ({"type": "found"}, False, set(), set(), "Sign in"),
        ({"type": "found"}, True, {"x"}, set(), "your own post"),
        ({"type": "found"}, True, set(), {"x"}, "already claimed"),
    ],
)
def test_claim_blockers(
    fields: dict[str, str], signed: bool, own: set[str], claimed: set[str], reason: str
) -> None:
    blocker = claim_blocker(public(**fields), signed_in=signed, own_ids=own, claimed_ids=claimed)
    assert blocker is not None
    assert reason in blocker


def test_an_eligible_item_has_no_blocker() -> None:
    found = public(type="found")
    assert claim_blocker(found, signed_in=True, own_ids={"y"}, claimed_ids={"z"}) is None


def test_answer_problems() -> None:
    questions = ["Colour?", "Brand?", "Where?"]
    problems = answer_problems(questions, ["Red", "  ", "x" * 501])
    assert problems == [
        "Question 2: please answer “Brand?”.",
        "Question 3: use at most 500 characters.",
    ]
    assert answer_problems(questions, ["a", "b", "c"]) == []


def test_build_update_keeps_status_and_validates() -> None:
    current = public(status="active", category="keys")
    request, problems = build_update(current, {"title": "New title", "color": "Blue",
                                               "description": "Long enough text.",
                                               "campus_area": "Gym", "date": "2026-12-01",
                                               "questions": ["Brand?"]})  # fmt: skip
    assert problems == []
    assert request is not None
    assert request.status is ItemStatus.ACTIVE
    assert request.category is ItemCategory.KEYS
    bad, problems = build_update(current, {"title": "x", "color": "", "description": "no",
                                           "campus_area": "G", "date": "2026-02-30",
                                           "questions": ["?"]})  # fmt: skip
    assert bad is None
    assert "Title: use 3 to 120 characters." in problems
    assert any(p.startswith("Ownership questions:") for p in problems)


def test_build_update_reports_an_unknown_problem_generically() -> None:
    current = public()
    request, problems = build_update(current, {"title": 5})
    assert request is None
    assert problems


def test_returned_update_copies_the_item() -> None:
    current = public(questions=["Brand?"], type="found")
    request = returned_update(current)
    assert request.status is ItemStatus.RETURNED
    assert (request.title, request.questions) == (current.title, ["Brand?"])
    assert request.thumbnail_data_url is None


def test_iso_day() -> None:
    assert iso_day(datetime.date(2026, 12, 1), "x") == "2026-12-01"
    assert iso_day(None, "2026-11-30") == "2026-11-30"


def test_question_lines() -> None:
    assert question_lines(" Brand?\n\n  Colour? \n") == ["Brand?", "Colour?"]


# --- claim form on item details --------------------------------------------------------


@pytest.mark.usefixtures("signed_in")
def test_a_claim_is_sent_with_the_answers(backend: FakeBackend) -> None:
    at = ok(view("item_detail", id="b"))
    assert at.text_area(key="claim-b-0").label == "Colour of the keyring?"
    at.text_area(key="claim-b-0").input("  Red  ")
    at = ok(button(at, "Send my claim").click().run())
    sent = backend.last("POST", "/items/b/claims")
    assert sent.content == b'{"answers":["Red"]}'
    assert len(sent.headers["idempotency-key"]) == 36
    assert "Your claim was sent" in words(at)
    button(at, "Follow my claims").click().run()


@pytest.mark.usefixtures("signed_in")
def test_an_unanswered_question_is_not_sent(backend: FakeBackend) -> None:
    at = ok(button(view("item_detail", id="b"), "Send my claim").click().run())
    assert "Question 1: please answer" in words(at)
    assert not any(r.url.path.endswith("/claims") and r.method == "POST" for r in backend.requests)


@pytest.mark.usefixtures("signed_in")
def test_a_refused_claim_keeps_its_idempotency_key(backend: FakeBackend) -> None:
    backend.fail["POST /items/b/claims"] = error(409, "claim_exists")
    at = view("item_detail", id="b")
    at.text_area(key="claim-b-0").input("Red")
    at = ok(button(at, "Send my claim").click().run())
    assert "You have already claimed this item." in words(at)
    first = backend.last("POST", "/items/b/claims").headers["idempotency-key"]
    at = ok(button(at, "Send my claim").click().run())
    assert backend.last("POST", "/items/b/claims").headers["idempotency-key"] == first


@pytest.mark.usefixtures("signed_in")
def test_no_questions_sends_an_empty_claim(backend: FakeBackend) -> None:
    backend.items.append(item("d", type="found", title="Grey scarf"))
    at = ok(view("item_detail", id="d"))
    assert "asked no questions" in words(at)
    ok(button(at, "Send my claim").click().run())
    assert backend.last("POST", "/items/d/claims").content == b'{"answers":[]}'


@pytest.mark.usefixtures("signed_in")
@pytest.mark.parametrize(
    ("setup", "item_id", "reason"),
    [
        ("own", "b", "This is your own post."),
        ("claimed", "b", "You have already claimed this item"),
        ("none", "c", "already been returned"),
    ],
)
def test_ineligible_items_show_no_form(
    backend: FakeBackend, setup: str, item_id: str, reason: str
) -> None:
    if setup == "own":
        backend.mine = ["b"]
    if setup == "claimed":
        backend.my_claims = [claim("b_u1", "b")]
    at = ok(view("item_detail", id=item_id))
    assert reason in words(at)
    assert not [b for b in at.button if b.label == "Send my claim"]


def test_lost_items_have_no_claim_section(backend: FakeBackend) -> None:
    at = ok(view("item_detail", id="a"))
    assert "Is this yours?" not in words(at)
    assert backend.requests[-1].url.path != "/api/v1/claims"


@pytest.mark.usefixtures("backend")
def test_guests_are_asked_to_sign_in_to_claim() -> None:
    at = ok(view("item_detail", id="b"))
    assert "Sign in to claim this item." in words(at)
    assert not [b for b in at.button if b.label == "Send my claim"]


@pytest.mark.usefixtures("signed_in")
def test_an_expired_session_counts_as_a_guest(backend: FakeBackend) -> None:
    backend.fail["GET /me/items"] = error(401, "unauthenticated")
    assert "Sign in to claim this item." in words(ok(view("item_detail", id="b")))


@pytest.mark.usefixtures("signed_in")
def test_a_failed_eligibility_check_is_shown(backend: FakeBackend) -> None:
    backend.fail["GET /claims"] = error(503, "temporarily_unavailable")
    assert "temporarily unavailable" in words(ok(view("item_detail", id="b")))


# --- Claims page -----------------------------------------------------------------------


@pytest.mark.usefixtures("backend")
def test_claims_page_asks_guests_to_sign_in() -> None:
    at = ok(view("claims"))
    assert "Sign in to see claims" in words(at)
    assert auth_links(at)


@pytest.mark.usefixtures("signed_in")
def test_claims_page_empty_states(backend: FakeBackend) -> None:
    at = ok(view("claims"))
    text = words(at)
    assert "No claims on your items" in text
    assert "You have not claimed anything" in text
    assert "0 waiting for your decision." in text
    button(at, "Browse items").click().run()
    assert backend.last("GET", "/claims")


@pytest.mark.usefixtures("signed_in")
def test_claims_page_lists_both_sides_without_html_injection(backend: FakeBackend) -> None:
    backend.received = [
        claim("old", "b", status="rejected", createdAt=1),
        claim("new", "b", itemTitle="<b>Red keys</b>", answers=["Red"],
              expectedDetails="Scratch on the back"),
    ]  # fmt: skip
    backend.my_claims = [
        claim("m", "x", status="accepted", answers=["Mine"]),
        claim("p", "y", itemTitle=""),
    ]
    at = ok(view("claims"))
    text = words(at)
    assert "1 waiting for your decision." in text
    assert "<b>Red keys</b>" in [t.value for t in at.text]  # shown as plain text
    assert "<b>Red keys</b>" not in "".join(e.proto.body for e in at.get("html"))
    assert "1. Red" in text
    assert "Scratch on the back" in text
    assert "The finder accepted your claim" in text
    assert "Not accepted" in text
    assert "Untitled item" in text
    assert [e.label for e in at.expander] == ["My answers"]  # none for a claim without answers
    keys = [b.key for b in at.button if b.label == "Accept"]
    assert keys == ["accept-new"]  # only the pending claim can be decided
    button(at, "View item", "view-mine-m").click().run()


@pytest.mark.usefixtures("signed_in")
@pytest.mark.parametrize(
    ("label", "decision", "verb"),
    [("Accept", "accepted", "accepted"), ("Decline", "rejected", "declined")],
)
def test_the_finder_decides(backend: FakeBackend, label: str, decision: str, verb: str) -> None:
    backend.received = [claim("c1", "b", claimantName="Omar")]
    at = ok(button(view("claims"), label).click().run())
    if label == "Decline":  # irreversible: the finder confirms first
        assert not [r for r in backend.requests if r.url.path.endswith("/decision")]
        assert "cannot be undone" in words(at)
        at = ok(button(at, "Yes, decline").click().run())
    sent = backend.last("POST", "/claims/c1/decision")
    assert sent.content == f'{{"decision":"{decision}"}}'.encode()
    assert f"You {verb} the claim from Omar." in words(at)
    assert not [b for b in at.button if b.label == "Accept"]


@pytest.mark.usefixtures("signed_in")
def test_a_refused_decision_is_explained(backend: FakeBackend) -> None:
    backend.received = [claim("c1", "b")]
    backend.fail["POST /claims/c1/decision"] = error(409, "invalid_state")
    at = ok(button(view("claims"), "Accept").click().run())
    assert "no longer possible" in words(at)


@pytest.mark.usefixtures("signed_in")
@pytest.mark.parametrize("failing", ["GET /claims", "GET /me"])
def test_claims_page_load_errors(backend: FakeBackend, failing: str) -> None:
    backend.fail[failing] = error(503, "temporarily_unavailable")
    assert "temporarily unavailable" in words(ok(view("claims")))


@pytest.mark.usefixtures("signed_in")
def test_claims_page_with_an_expired_session(backend: FakeBackend) -> None:
    backend.fail["GET /me"] = error(401, "unauthenticated")
    assert "Sign in to see claims" in words(ok(view("claims")))


@pytest.mark.usefixtures("signed_in")
def test_received_claims_view_their_item(backend: FakeBackend) -> None:
    backend.received = [claim("c1", "b", status="accepted")]
    at = ok(view("claims"))
    assert "No questions were asked." in words(at)
    assert "None saved." in words(at)
    button(at, "View item").click().run()


# --- My posts --------------------------------------------------------------------------


@pytest.mark.usefixtures("backend")
def test_my_posts_asks_guests_to_sign_in() -> None:
    assert "Sign in to see your posts" in words(ok(view("my_posts")))


@pytest.mark.usefixtures("signed_in")
def test_my_posts_empty_state(backend: FakeBackend) -> None:
    backend.mine = []
    at = ok(view("my_posts"))
    assert "You have not posted anything yet" in words(at)
    button(at, "Report a lost or found item").click().run()


@pytest.mark.usefixtures("signed_in")
def test_my_posts_lists_only_my_items_and_pending_claims(backend: FakeBackend) -> None:
    backend.mine = ["a", "b", "c"]
    backend.received = [claim("c1", "b"), claim("c2", "b", status="accepted")]
    at = ok(view("my_posts"))
    text = words(at)
    assert "Black earbuds" in text
    assert "1 claim(s) waiting for your decision." in text
    assert "Returned items are closed" in text
    assert [b.key for b in at.button if b.label == "Mark returned"] == ["return-a", "return-b"]
    assert [b.key for b in at.button if b.label == "Review claims"] == ["claims-b"]
    labels = [e.label for e in at.expander]
    assert labels.count("Private proof notes") == 2  # found items only (b and c)
    button(at, "Review claims").click().run()


@pytest.mark.usefixtures("signed_in")
def test_view_details_from_my_posts(backend: FakeBackend) -> None:
    backend.items[0]["createdAt"] = 0
    at = ok(view("my_posts"))
    button(at, "View details", "view-a").click().run()
    assert backend.last("GET", "/me/items")


@pytest.mark.usefixtures("signed_in")
def test_editing_a_lost_item_offers_no_ownership_questions(backend: FakeBackend) -> None:
    backend.items[0] |= {"type": "lost", "questions": ["Kept as it is?"]}
    at = ok(view("my_posts"))
    assert "questions-a" not in [t.key for t in at.text_area]
    ok(at.button(key="FormSubmitter:edit-a-Save changes").click().run())
    assert '"questions":["Kept as it is?"]' in backend.last("PUT", "/items/a").content.decode()


@pytest.mark.usefixtures("signed_in")
def test_editing_an_item(backend: FakeBackend) -> None:
    backend.items[0]["type"] = "found"
    at = ok(view("my_posts"))
    at.text_input(key="title-a").input("Black wireless earbuds")
    at.text_area(key="questions-a").input("Brand?\n\nCase colour?")
    at = ok(at.button(key="FormSubmitter:edit-a-Save changes").click().run())
    body = backend.last("PUT", "/items/a").content.decode()
    assert '"title":"Black wireless earbuds"' in body
    assert '"questions":["Brand?","Case colour?"]' in body
    assert '"status":"active"' in body
    assert "thumbnail" not in body
    assert "Saved your changes" in words(at)


@pytest.mark.usefixtures("signed_in")
def test_an_unreadable_stored_date_starts_the_editor_today(backend: FakeBackend) -> None:
    backend.items[0]["date"] = "someday"
    at = ok(view("my_posts"))
    assert at.date_input(key="date-a").value == datetime.datetime.now(tz=datetime.UTC).date()


@pytest.mark.usefixtures("signed_in")
def test_an_invalid_edit_is_not_sent(backend: FakeBackend) -> None:
    at = ok(view("my_posts"))
    at.text_input(key="title-a").input("x")
    at = ok(at.button(key="FormSubmitter:edit-a-Save changes").click().run())
    assert "Title: use 3 to 120 characters." in words(at)
    assert not [r for r in backend.requests if r.method == "PUT"]


@pytest.mark.usefixtures("signed_in")
def test_a_refused_edit_is_explained(backend: FakeBackend) -> None:
    backend.fail["PUT /items/a"] = error(403, "forbidden")
    at = ok(view("my_posts"))
    at = ok(at.button(key="FormSubmitter:edit-a-Save changes").click().run())
    assert "You are not allowed to do this." in words(at)


@pytest.mark.usefixtures("signed_in")
def test_deleting_needs_confirmation(backend: FakeBackend) -> None:
    at = ok(button(view("my_posts"), "Delete", "delete-a").click().run())
    assert "Delete this post for good?" in words(at)
    assert not [r for r in backend.requests if r.method == "DELETE"]
    at = ok(button(at, "Cancel").click().run())
    assert "Delete this post for good?" not in words(at)
    at = ok(button(at, "Delete", "delete-a").click().run())
    at = ok(button(at, "Yes, delete it").click().run())
    assert backend.last("DELETE", "/items/a")
    assert "Deleted “Black earbuds”." in words(at)
    assert "You have not posted anything yet" in words(at)


def selected_tab(at: AppTest) -> int:
    """The tab the browser shows first: Streamlit sends it as ``default_tab_index``."""

    def walk(node: Any) -> list[int]:
        proto = getattr(node, "proto", None)
        here = []
        if isinstance(proto, BlockProto) and proto.WhichOneof("type") == "tab_container":
            here = [proto.tab_container.default_tab_index]
        return here + [i for child in getattr(node, "children", {}).values() for i in walk(child)]

    (index,) = walk(at._tree)
    return index


@pytest.mark.usefixtures("signed_in")
def test_deleting_a_returned_post_keeps_its_tab_and_confirmation(backend: FakeBackend) -> None:
    """Phase 12, Chrome: untracked tabs went back to "Open" after Delete on "Returned", so
    the confirmation was hidden and the button seemed to do nothing."""
    backend.mine = ["a", "c"]
    at = ok(view("my_posts"))
    assert selected_tab(at) == 0
    at.session_state[my_posts.TAB] = "returned"  # what choosing the tab records
    at = ok(at.run())
    assert selected_tab(at) == 1
    at = ok(button(at, "Delete", "delete-c").click().run())
    assert selected_tab(at) == 1
    assert "Delete this post for good?" in words(at)
    at = ok(button(at, "Yes, delete it").click().run())
    assert backend.last("DELETE", "/items/c")
    assert [t.label for t in at.tabs] == ["Open · 1", "Returned · 0"]
    assert selected_tab(at) == 1  # still the chosen tab, although its label changed


@pytest.mark.parametrize(
    ("label", "name"), [("Returned · 3", "returned"), ("Open · 0", "open"), (None, "open")]
)
def test_the_chosen_tab_is_remembered_by_name(label: str | None, name: str) -> None:
    def script(label: str | None) -> None:
        import streamlit as st

        from findback_frontend.views import my_posts

        if label is not None:
            st.session_state[my_posts.TABS] = label
        my_posts._remember_tab()

    at = ok(AppTest.from_function(script, args=(label,)).run())
    assert at.session_state[my_posts.TAB] == name


@pytest.mark.usefixtures("signed_in")
def test_a_refused_delete_is_explained(backend: FakeBackend) -> None:
    backend.fail["DELETE /items/a"] = error(404, "not_found")
    at = ok(button(view("my_posts"), "Delete", "delete-a").click().run())
    at = ok(button(at, "Yes, delete it").click().run())
    assert "does not exist or was removed" in words(at)


@pytest.mark.usefixtures("signed_in")
def test_marking_returned(backend: FakeBackend) -> None:
    at = ok(button(view("my_posts"), "Mark returned", "return-a").click().run())
    assert "This cannot be undone." in words(at)
    at = ok(button(at, "Yes, it was returned").click().run())
    assert '"status":"returned"' in backend.last("PUT", "/items/a").content.decode()
    assert "Marked as returned: “Black earbuds”." in words(at)
    assert not [b for b in at.button if b.label == "Mark returned"]


@pytest.mark.usefixtures("signed_in")
def test_proof_notes_are_loaded_only_on_request_and_saved(backend: FakeBackend) -> None:
    backend.mine = ["b"]
    backend.secrets = {"b": "Scratch on the back"}
    at = ok(view("my_posts"))
    assert not [r for r in backend.requests if r.url.path.endswith("/secret")]
    assert "Scratch on the back" not in words(at)
    at = ok(at.toggle(key="show-secret-b").set_value(True).run())
    assert at.text_area(key="secret-text-b").value == "Scratch on the back"
    at.text_area(key="secret-text-b").input("Scratch and a sticker")
    at = ok(at.button(key="FormSubmitter:secret-b-Save notes").click().run())
    assert backend.secrets["b"] == "Scratch and a sticker"
    assert "proof notes were saved" in words(at)


@pytest.mark.usefixtures("signed_in")
@pytest.mark.parametrize("failing", ["GET /items/b/secret", "PUT /items/b/secret"])
def test_proof_note_errors(backend: FakeBackend, failing: str) -> None:
    backend.mine = ["b"]
    backend.fail[failing] = error(403, "forbidden")
    at = ok(ok(view("my_posts")).toggle(key="show-secret-b").set_value(True).run())
    if failing.startswith("PUT"):
        at = ok(at.button(key="FormSubmitter:secret-b-Save notes").click().run())
    assert "You are not allowed to do this." in words(at)


@pytest.mark.usefixtures("signed_in")
@pytest.mark.parametrize("failing", ["GET /me/items", "GET /claims", "GET /me"])
def test_my_posts_load_errors(backend: FakeBackend, failing: str) -> None:
    backend.fail[failing] = error(503, "temporarily_unavailable")
    assert "temporarily unavailable" in words(ok(view("my_posts")))


# --- reporting a post (parity with the original "Report post") -------------------------

REPORT_SUBMIT = "FormSubmitter:report-item-b-Send report"


def report_labels(at: AppTest) -> list[str]:
    return [e.label for e in at.expander if e.label == "Report this post"]


@pytest.mark.usefixtures("signed_in")
def test_another_users_post_can_be_reported(backend: FakeBackend) -> None:
    at = ok(view("item_detail", id="b"))
    assert report_labels(at) == ["Report this post"]
    at.text_area(key="report-reason-item-b").input("Asks for a fee before returning it.")
    at = ok(at.button(key=REPORT_SUBMIT).click().run())
    assert "Tick the box" in words(at)
    at.checkbox(key="sure-item-b").check()
    at.text_area(key="report-reason-item-b").input("bad")
    at = ok(at.button(key=REPORT_SUBMIT).click().run())
    assert "Describe the problem in 5 to 500 characters." in words(at)
    assert not backend.reports
    at.text_area(key="report-reason-item-b").input("Asks for a fee before returning it.")
    at = ok(at.button(key=REPORT_SUBMIT).click().run())
    assert backend.reports == [
        {"targetType": "item", "targetId": "b", "reason": "Asks for a fee before returning it."}
    ]
    assert "Your report was sent to the FindBack team." in words(at)
    assert not report_labels(at)  # sent once; the form is not offered again on this page


@pytest.mark.usefixtures("signed_in")
def test_own_post_has_no_report_form_but_points_to_my_posts(
    backend: FakeBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone: list[str] = []
    monkeypatch.setattr(routes, "go", lambda name, *_: gone.append(name))
    at = ok(view("item_detail", id="a"))
    assert not report_labels(at)
    assert "This is your post." in words(at)
    ok(button(at, "Open My posts").click().run())
    assert gone == [routes.MY_POSTS]
    assert not [r for r in backend.requests if r.url.path.endswith("/reports")]


@pytest.mark.usefixtures("backend")
def test_a_guest_is_not_offered_a_report_form() -> None:
    assert not report_labels(ok(view("item_detail", id="b")))


@pytest.mark.usefixtures("signed_in")
def test_without_knowing_whose_post_it_is_no_report_form_is_offered(
    backend: FakeBackend,
) -> None:
    backend.fail["GET /me/items"] = error(503, "temporarily_unavailable")
    assert not report_labels(ok(view("item_detail", id="b")))


@pytest.mark.usefixtures("signed_in")
def test_a_refused_report_keeps_its_key_for_the_retry(backend: FakeBackend) -> None:
    backend.fail["POST /reports"] = error(429, "rate_limited")
    at = ok(view("item_detail", id="b"))
    at.text_area(key="report-reason-item-b").input("Fake post.")
    at.checkbox(key="sure-item-b").check()
    at = ok(at.button(key=REPORT_SUBMIT).click().run())
    assert "Too many requests" in words(at)
    first = backend.last("POST", "/reports").headers["idempotency-key"]
    del backend.fail["POST /reports"]
    at = ok(at.button(key=REPORT_SUBMIT).click().run())
    assert backend.last("POST", "/reports").headers["idempotency-key"] == first
    assert len(backend.reports) == 1
