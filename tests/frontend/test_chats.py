"""Chats: API client calls and the Chats page (AppTest against the fake backend)."""

import json
from typing import Any

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_contracts.ai import ScamCheckResponse
from findback_contracts.auth import MeResponse
from findback_contracts.chats import ChatView
from findback_contracts.enums import ReportTargetType
from findback_frontend.api_client import ApiError
from findback_frontend.views import chats as chats_view
from tests.frontend.fake_backend import FakeBackend, chat, claim, error, item, message

TIMEOUT = 30
KEY = "key-0123456789abcdef"


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    fake = FakeBackend(
        items=[item("b", title="Red keys", type="found")],
        chats=[chat("b_u2", itemTitle="Red keys")],
        received=[claim("b_u2", "b", claimantName="Omar", status="accepted",
                        answers=["SECRET-ANSWER"], expectedDetails="SECRET-NOTE")],
        messages={"b_u2": [message("m1", "u2", "Hi, they are mine!"),
                           message("m2", "u1", "Great, meet at the library?", 1_765_200_000_100)]},
    )  # fmt: skip
    monkeypatch.setattr(session, "client_factory", fake.factory)
    return fake


@pytest.fixture
def signed_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session, "session_token", lambda: "session-1")


def page(**query: str) -> AppTest:
    def script() -> None:
        from findback_frontend.views import chats

        chats.render()

    at = AppTest.from_function(script, default_timeout=TIMEOUT)
    for key, value in query.items():
        at.query_params[key] = value
    return at.run()


def ok(at: AppTest) -> AppTest:
    assert not at.exception, [e.value for e in at.exception]
    return at


def button(at: AppTest, label: str) -> Any:
    return next(b for b in at.button if b.label == label)


def words(at: AppTest) -> str:
    parts: list[object] = [*[e.value for e in at.text], *[e.value for e in at.caption]]
    for kind in ("success", "error", "warning", "info"):
        parts += [e.value for e in getattr(at, kind)]
    parts += [e.proto.body for e in at.get("html")]
    return "\n".join(str(p) for p in parts)


def posted(backend: FakeBackend, suffix: str) -> list[Any]:
    return [r for r in backend.requests if r.method == "POST" and r.url.path.endswith(suffix)]


# --- API client ----------------------------------------------------------------------------


def test_client_chat_reads(backend: FakeBackend) -> None:
    with backend.client("s") as api:
        assert [c.id for c in api.list_chats()] == ["b_u2"]
        assert api.get_chat("b_u2").item_title == "Red keys"
        first = api.chat_messages("b_u2")
        later = api.chat_messages("b_u2", first.next_cursor)
    assert [m.id for m in first.messages] == ["m1", "m2"]
    assert first.next_cursor == "2"
    assert later.messages == []
    polls = [r for r in backend.requests if r.url.path.endswith("/messages")]
    assert "after" not in polls[0].url.params
    assert polls[1].url.params["after"] == "2"


def test_client_chat_writes_send_idempotency_keys(backend: FakeBackend) -> None:
    with backend.client("s") as api:
        sent = api.send_message("b_u2", "On my way", KEY)
        report_id = api.report(ReportTargetType.CHAT, "b_u2", "Asked me for money.", KEY)
        blocked = api.block_chat("b_u2", KEY)
    assert sent.text == "On my way"
    assert report_id == "r1"
    assert blocked.status.value == "blocked"
    assert json.loads(backend.last("POST", "/chats/b_u2/messages").content) == {"text": "On my way"}
    assert json.loads(backend.last("POST", "/reports").content) == {
        "targetType": "chat",
        "targetId": "b_u2",
        "reason": "Asked me for money.",
    }
    for path in ("/chats/b_u2/messages", "/reports", "/chats/b_u2/block"):
        assert backend.last("POST", path).headers["idempotency-key"] == KEY


def test_client_return_and_scam_check(backend: FakeBackend) -> None:
    backend.scam = {"isSuspicious": True, "riskLevel": "warning", "reasons": ["Asks for a fee"]}
    with backend.client("s") as api:
        result = api.scam_check("b_u2")
        closed = api.return_through_chat("b_u2", KEY)
    assert result.reasons == ["Asks for a fee"]
    assert backend.last("POST", "/chats/b_u2/scam-check").content == b""
    assert closed.status.value == "closed"


def test_client_chat_ids_are_escaped(backend: FakeBackend) -> None:
    with backend.client("s") as api, pytest.raises(ApiError):
        api.get_chat("a/../b")
    assert backend.requests[-1].url.raw_path.endswith(b"/chats/a%2F..%2Fb")


# --- message polling -----------------------------------------------------------------------


class _Api:
    """Only the message call, with scripted pages."""

    def __init__(self, pages: list[dict[str, Any]]) -> None:
        self.pages = pages
        self.afters: list[str | None] = []

    def chat_messages(self, chat_id: str, after: str | None = None) -> Any:
        from findback_contracts.chats import MessageListResponse

        del chat_id
        self.afters.append(after)
        return MessageListResponse.model_validate(self.pages.pop(0))


@pytest.fixture
def state(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    fake_state: dict[str, Any] = {}
    monkeypatch.setattr(st, "session_state", fake_state)
    return fake_state


@pytest.mark.usefixtures("state")
def test_refresh_merges_by_id_and_keeps_the_cursor() -> None:
    api = _Api([
        {"messages": [message("m1", "u2", "a", 1), message("m2", "u1", "b", 2)],
         "nextCursor": "c2"},
        {"messages": [message("m2", "u1", "b", 2), message("m3", "u2", "c", 3)],
         "nextCursor": "c3"},
        {"messages": [], "nextCursor": "c3"},
    ])  # fmt: skip
    assert [m.id for m in chats_view.refresh(api, "x")] == ["m1", "m2"]  # type: ignore[arg-type]
    assert [m.id for m in chats_view.refresh(api, "x")] == ["m1", "m2", "m3"]  # type: ignore[arg-type]
    assert [m.id for m in chats_view.refresh(api, "x")] == ["m1", "m2", "m3"]  # type: ignore[arg-type]
    assert api.afters == [None, "c2", "c3"]


@pytest.mark.usefixtures("state")
def test_refresh_reloads_after_a_truncated_overlap() -> None:
    api = _Api([
        {"messages": [message("m1", "u2", "a", 1)], "nextCursor": "c1"},
        {"messages": [], "nextCursor": "c1", "overlapTruncated": True},
        {"messages": [message("m1", "u2", "a", 1), message("m9", "u2", "z", 9)],
         "nextCursor": "c9"},
    ])  # fmt: skip
    chats_view.refresh(api, "x")  # type: ignore[arg-type]
    assert [m.id for m in chats_view.refresh(api, "x")] == ["m1", "m9"]  # type: ignore[arg-type]
    assert api.afters == [None, "c1", None]


@pytest.mark.usefixtures("state")
def test_refresh_reads_full_pages_until_a_short_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chats_view, "MESSAGES_PAGE_MAX", 2)
    api = _Api([
        {"messages": [message("m1", "u", "a", 1), message("m2", "u", "b", 2)], "nextCursor": "2"},
        {"messages": [message("m3", "u", "c", 3)], "nextCursor": "3"},
    ])  # fmt: skip
    assert len(chats_view.refresh(api, "x")) == 3  # type: ignore[arg-type]
    assert api.afters == [None, "2"]


@pytest.mark.usefixtures("state")
def test_refresh_stops_after_the_page_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chats_view, "MESSAGES_PAGE_MAX", 1)
    monkeypatch.setattr(chats_view, "MAX_PAGES", 2)
    api = _Api([{"messages": [message(f"m{n}", "u", "a", n)], "nextCursor": None}
                for n in range(3)])  # fmt: skip
    assert len(chats_view.refresh(api, "x")) == 2  # type: ignore[arg-type]
    assert api.afters == [None, None]


# --- helpers ---------------------------------------------------------------------------------


def test_people_and_status_lines() -> None:
    view = ChatView.model_validate(chat("b_u2"))
    finder = chats_view.people_of(view, MeResponse(uid="u1", display_name="F"), {"b_u2": "Omar"})
    assert (finder.other, finder.finder) == ("Omar", True)
    unknown = chats_view.people_of(view, MeResponse(uid="u1", display_name="F"), {})
    assert unknown.other == "The claimant"
    claimant = chats_view.people_of(view, MeResponse(uid="u2", display_name="C"), {})
    assert (claimant.other, claimant.finder) == ("The finder", False)
    blocked_by_me = ChatView.model_validate(chat("x", status="blocked", blockedBy="u1"))
    blocked_by_them = ChatView.model_validate(chat("x", status="blocked", blockedBy="u2"))
    assert "You blocked" in chats_view.status_line(blocked_by_me, finder)
    assert "was blocked" in chats_view.status_line(blocked_by_them, finder)
    left = ChatView.model_validate(chat("x", status="blocked", blockedBy="deleted-account"))
    assert chats_view.status_line(left, finder) == chats_view.ACCOUNT_DELETED
    assert "deleted their account" in chats_view.ACCOUNT_DELETED


# --- the page --------------------------------------------------------------------------------


@pytest.mark.usefixtures("backend")
def test_guests_are_asked_to_sign_in() -> None:
    assert "Sign in to see your chats" in words(ok(page()))


@pytest.mark.usefixtures("signed_in")
def test_no_chats_yet(backend: FakeBackend) -> None:
    backend.chats = []
    at = ok(page())
    assert "No chats yet" in words(at)
    button(at, "Go to claims").click().run()


@pytest.mark.usefixtures("signed_in")
def test_long_conversation_titles_wrap_instead_of_being_cut(backend: FakeBackend) -> None:
    """Chrome, 1024 px with the sidebar open: the single-line label hid title and status."""
    backend.chats = [chat("c1"), chat("c2")]
    at = ok(page())
    listed = [b for b in at.button if (b.key or "").startswith("open-")]
    assert len(listed) == 2
    assert all(b.proto.wrap for b in listed)


@pytest.mark.usefixtures("signed_in")
def test_the_list_without_a_selection(backend: FakeBackend) -> None:
    backend.chats.append(chat("c_u3", itemTitle="", status="closed", updatedAt=1))
    at = ok(page())
    labels = [b.label for b in at.button if b.key and b.key.startswith("open-")]
    assert labels == ["Red keys · Open", "Untitled item · Closed"]
    assert "Pick a conversation" in words(at)
    assert not [r for r in backend.requests if r.url.path.endswith("/messages")]  # no polling
    button(at, "Red keys · Open").click().run()


@pytest.mark.usefixtures("signed_in")
@pytest.mark.usefixtures("backend")
def test_an_open_chat_shows_messages_item_and_claim_but_no_private_data() -> None:
    at = ok(page(id="b_u2"))
    text = words(at)
    assert "Red keys" in text
    assert "With Omar · Claim: Accepted · Chat: Open" in text
    assert "Hi, they are mine!" in [t.value for t in at.text]
    assert any(c.value.startswith("Omar · ") for c in at.caption)
    assert any(c.value.startswith("You · ") for c in at.caption)
    assert [m.name for m in at.chat_message] == ["assistant", "user"]
    assert "SECRET-ANSWER" not in text
    assert "SECRET-NOTE" not in text
    assert at.toggle(key="live-b_u2").value is True
    button(at, "View item").click().run()


@pytest.mark.usefixtures("signed_in")
def test_message_text_is_never_rendered_as_html(backend: FakeBackend) -> None:
    backend.messages["b_u2"] = [message("m1", "u2", "<img src=x onerror=alert(1)>")]
    at = ok(page(id="b_u2"))
    assert "<img src=x onerror=alert(1)>" in [t.value for t in at.text]
    assert "onerror" not in "".join(e.proto.body for e in at.get("html"))


@pytest.mark.usefixtures("signed_in")
def test_an_empty_thread(backend: FakeBackend) -> None:
    backend.messages = {}
    assert "No messages yet" in words(ok(page(id="b_u2")))


@pytest.mark.usefixtures("signed_in")
def test_sending_a_message(backend: FakeBackend) -> None:
    at = ok(page(id="b_u2"))
    at.text_area(key="message-b_u2").input("See you at 3 pm")
    at = ok(at.button(key="FormSubmitter:send-b_u2-Send").click().run())
    assert json.loads(backend.last("POST", "/chats/b_u2/messages").content) == {
        "text": "See you at 3 pm"
    }
    assert "See you at 3 pm" in [t.value for t in at.text]
    assert at.text_area(key="message-b_u2").value == ""


@pytest.mark.usefixtures("signed_in")
def test_an_empty_message_is_not_sent(backend: FakeBackend) -> None:
    at = ok(page(id="b_u2"))
    at.text_area(key="message-b_u2").input("   ")
    at = ok(at.button(key="FormSubmitter:send-b_u2-Send").click().run())
    assert "Write a message first." in words(at)
    assert not posted(backend, "/messages")


@pytest.mark.usefixtures("signed_in")
def test_a_failed_send_keeps_the_text_and_its_key(backend: FakeBackend) -> None:
    backend.fail["POST /chats/b_u2/messages"] = error(503, "temporarily_unavailable")
    at = ok(page(id="b_u2"))
    at.text_area(key="message-b_u2").input("Hello")
    at = ok(at.button(key="FormSubmitter:send-b_u2-Send").click().run())
    assert "temporarily unavailable" in words(at)
    assert at.text_area(key="message-b_u2").value == "Hello"
    at = ok(at.button(key="FormSubmitter:send-b_u2-Send").click().run())
    keys = [r.headers["idempotency-key"] for r in posted(backend, "/messages")]
    assert len(keys) == 2
    assert keys[0] == keys[1]
    at.text_area(key="message-b_u2").input("Hello again")
    ok(at.button(key="FormSubmitter:send-b_u2-Send").click().run())
    assert posted(backend, "/messages")[-1].headers["idempotency-key"] != keys[0]


@pytest.mark.usefixtures("signed_in")
def test_blocking_needs_confirmation(backend: FakeBackend) -> None:
    at = ok(button(page(id="b_u2"), "Block chat").click().run())
    assert "Block this chat?" in words(at)
    at = ok(button(at, "Cancel").click().run())
    assert not posted(backend, "/block")
    at = ok(button(button(at, "Block chat").click().run(), "Yes, block").click().run())
    assert posted(backend, "/block")
    text = words(at)
    assert "You blocked this chat." in text
    assert "Chat: Blocked" in text
    assert not [t for t in at.text_area if t.key == "message-b_u2"]
    assert not [b for b in at.button if b.label == "Block chat"]


@pytest.mark.usefixtures("signed_in")
def test_the_finder_confirms_the_hand_over(backend: FakeBackend) -> None:
    at = ok(button(page(id="b_u2"), "Item handed over").click().run())
    assert "This cannot be undone." in words(at)
    at = ok(button(at, "Yes, it was returned").click().run())
    assert posted(backend, "/chats/b_u2/return")
    assert "Marked as returned" in words(at)
    assert "Closed: item returned" in words(at)


@pytest.mark.usefixtures("signed_in")
def test_a_refused_action_is_explained(backend: FakeBackend) -> None:
    backend.fail["POST /chats/b_u2/return"] = error(403, "forbidden")
    at = ok(button(page(id="b_u2"), "Item handed over").click().run())
    at = ok(button(at, "Yes, it was returned").click().run())
    assert "You are not allowed to do this." in words(at)


@pytest.mark.usefixtures("signed_in")
def test_the_claimant_cannot_mark_returned(backend: FakeBackend) -> None:
    backend.chats = [chat("b_u1", finderUid="u2", claimantUid="u1", itemTitle="Red keys")]
    backend.my_claims = [claim("b_u1", "b", status="accepted")]
    at = ok(page(id="b_u1"))
    assert "With The finder · Claim: Accepted" in words(at)
    assert not [b for b in at.button if b.label == "Item handed over"]
    assert [b for b in at.button if b.label == "Block chat"]


@pytest.mark.usefixtures("signed_in")
def test_an_unknown_claim_status_is_shown_as_accepted(backend: FakeBackend) -> None:
    backend.received = []
    assert "With The claimant · Claim: Accepted" in words(ok(page(id="b_u2")))


@pytest.mark.usefixtures("signed_in")
def test_a_blocked_chat_turns_off_live_updates(backend: FakeBackend) -> None:
    backend.chats = [chat("b_u2", status="blocked", blockedBy="u2")]
    at = ok(page(id="b_u2"))
    assert "This chat was blocked" in words(at)
    assert not at.toggle


@pytest.mark.usefixtures("signed_in")
@pytest.mark.parametrize(
    ("scam", "expected"),
    [
        ({"advice": "Meet in public."}, "could not be checked automatically"),
        ({"isSuspicious": True, "riskLevel": "warning", "reasons": ["Asks for a fee"],
          "advice": "Never pay."}, "Possible warning signs"),
        ({"riskLevel": "safe"}, "No warning signs were found. This is not a guarantee."),
    ],
)  # fmt: skip
def test_scam_check_results(backend: FakeBackend, scam: dict[str, Any], expected: str) -> None:
    backend.scam = scam
    at = ok(button(page(id="b_u2"), "Check for scam signs").click().run())
    text = words(at)
    assert expected in text
    assert "model" not in text.lower()
    if scam.get("reasons"):
        assert "• Asks for a fee" in text


@pytest.mark.usefixtures("signed_in")
def test_a_failed_scam_check(backend: FakeBackend) -> None:
    backend.fail["POST /chats/b_u2/scam-check"] = error(429, "rate_limited")
    at = ok(button(page(id="b_u2"), "Check for scam signs").click().run())
    assert "Too many requests" in words(at)


def test_show_scam_result_without_advice() -> None:
    def script() -> None:
        from findback_contracts.ai import ScamCheckResponse
        from findback_frontend.views.chats import show_scam_result

        show_scam_result(ScamCheckResponse(risk_level="safe"))  # type: ignore[arg-type]

    at = ok(AppTest.from_function(script, default_timeout=TIMEOUT).run())
    assert not at.caption
    assert ScamCheckResponse().risk_level is None


@pytest.mark.usefixtures("signed_in")
def test_reporting_a_chat(backend: FakeBackend) -> None:
    at = ok(page(id="b_u2"))
    submit = "FormSubmitter:report-b_u2-Send report"
    at.text_area(key="report-reason-b_u2").input("He asked me to pay a fee.")
    at = ok(at.button(key=submit).click().run())
    assert "Tick the box" in words(at)
    at.text_area(key="report-reason-b_u2").input("abc")
    at.checkbox(key="sure-b_u2").check()
    at = ok(at.button(key=submit).click().run())
    assert "Describe the problem in 5 to 500 characters." in words(at)
    assert not backend.reports
    at.text_area(key="report-reason-b_u2").input("He asked me to pay a fee.")
    at = ok(at.button(key=submit).click().run())
    assert backend.reports == [
        {"targetType": "chat", "targetId": "b_u2", "reason": "He asked me to pay a fee."}
    ]
    assert "Your report was sent" in words(at)


@pytest.mark.usefixtures("signed_in")
def test_a_refused_report(backend: FakeBackend) -> None:
    backend.fail["POST /reports"] = error(429, "rate_limited")
    at = ok(page(id="b_u2"))
    at.text_area(key="report-reason-b_u2").input("Spam messages.")
    at.checkbox(key="sure-b_u2").check()
    at = ok(at.button(key="FormSubmitter:report-b_u2-Send report").click().run())
    assert "Too many requests" in words(at)


@pytest.mark.usefixtures("signed_in")
@pytest.mark.parametrize(
    "failing", ["GET /chats", "GET /chats/b_u2", "GET /claims", "GET /chats/b_u2/messages"]
)
def test_load_errors(backend: FakeBackend, failing: str) -> None:
    backend.fail[failing] = error(503, "temporarily_unavailable")
    assert "temporarily unavailable" in words(ok(page(id="b_u2")))


@pytest.mark.usefixtures("signed_in")
@pytest.mark.usefixtures("backend")
def test_a_chat_that_is_not_mine() -> None:
    """Found in Chrome (2026-12-17): the page said "This item does not exist"."""
    at = ok(page(id="zzz"))
    assert [e.value for e in at.error] == [chats_view.CHAT_NOT_FOUND]
    assert chats_view.CHAT_NOT_FOUND == "This conversation does not exist or is not one of yours."
    assert "item does not exist" not in words(at)


@pytest.mark.usefixtures("signed_in")
def test_open_chat_from_claims(backend: FakeBackend) -> None:
    backend.my_claims = [claim("x_u1", "x", status="accepted")]

    def script() -> None:
        from findback_frontend.views import claims

        claims.render()

    at = ok(AppTest.from_function(script, default_timeout=TIMEOUT).run())
    assert [b.key for b in at.button if b.label == "Open chat"] == [
        "chat-received-b_u2",
        "chat-mine-x_u1",
    ]
    next(b for b in at.button if b.key == "chat-received-b_u2").click().run()
    next(b for b in at.button if b.key == "chat-mine-x_u1").click().run()
