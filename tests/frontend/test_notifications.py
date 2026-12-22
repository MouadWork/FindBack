"""Notifications: API client, the sidebar badge and the Notifications page."""

from pathlib import Path
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_contracts.enums import NotificationType
from findback_contracts.notifications import NotificationView
from findback_frontend.api_client import ApiError
from findback_frontend.presentation import notification_text
from findback_frontend.views.notifications import badge_label, destination
from tests.frontend.fake_backend import FakeBackend, error, note

TIMEOUT = 30
APP = Path(__file__).resolve().parents[2] / "src" / "findback_frontend" / "streamlit_app.py"


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    fake = FakeBackend(
        notes=[
            note("claim_received__b_u2", "claim_received", "b_u2", updatedAt=1),
            note("new_message__b_u2__u1", "new_message", "b_u2", itemTitle="<b>Keys</b>"),
            note("item_returned__c_u2", "item_returned", "c_u2", read=True),
        ]
    )
    monkeypatch.setattr(session, "client_factory", fake.factory)
    return fake


@pytest.fixture
def signed_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session, "session_token", lambda: "session-1")


def page() -> AppTest:
    def script() -> None:
        from findback_frontend.views import notifications

        notifications.render()

    return AppTest.from_function(script, default_timeout=TIMEOUT).run()


def ok(at: AppTest) -> AppTest:
    assert not at.exception, [e.value for e in at.exception]
    return at


def words(at: AppTest) -> str:
    parts: list[object] = [*[e.value for e in at.text], *[e.value for e in at.caption]]
    for kind in ("success", "error"):
        parts += [e.value for e in getattr(at, kind)]
    parts += [e.proto.body for e in at.get("html")]
    return "\n".join(str(p) for p in parts)


def view(kind: str, ref: str = "b_u2", **fields: Any) -> NotificationView:
    return NotificationView.model_validate(note(f"{kind}__{ref}", kind, ref, **fields))


# --- helpers ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "target"),
    [
        ("claim_received", ("claims", None)),
        ("claim_rejected", ("claims", None)),
        ("claim_accepted", ("chats", "b_u2")),
        ("new_message", ("chats", "b_u2")),
        ("chat_blocked", ("chats", "b_u2")),
        ("item_returned", ("chats", "b_u2")),
    ],
)
def test_every_type_has_a_destination_and_a_sentence(
    kind: str, target: tuple[str, str | None]
) -> None:
    assert destination(view(kind)) == target
    assert "“Red keys”" in notification_text(view(kind))
    assert set(NotificationType) == {NotificationType(k) for k in [
        "claim_received", "claim_accepted", "claim_rejected", "new_message", "chat_blocked",
        "item_returned"]}  # fmt: skip


def test_sentences_shorten_long_titles_and_name_missing_ones() -> None:
    assert "an item" in notification_text(view("new_message", itemTitle=""))
    assert len(notification_text(view("new_message", itemTitle="x" * 500))) < 120


def test_badge_label() -> None:
    assert badge_label(0) == "Notifications"
    assert badge_label(3) == "Notifications · 3 new"


# --- API client ------------------------------------------------------------------------------


def test_client_calls(backend: FakeBackend) -> None:
    with backend.client("s") as api:
        assert next(n.id for n in api.notifications()) == "claim_received__b_u2"
        assert api.unread_count() == 2
        assert api.mark_notification_read("claim_received__b_u2").read is True
        assert api.unread_count() == 1
        assert api.mark_all_notifications_read() == 0
    assert backend.last("POST", "/notifications/read-all").content == b""


def test_client_escapes_ids_and_reports_errors(backend: FakeBackend) -> None:
    with backend.client("s") as api, pytest.raises(ApiError) as raised:
        api.mark_notification_read("a/../b")
    assert raised.value.code == "not_found"
    assert backend.requests[-1].url.raw_path.endswith(b"/notifications/a%2F..%2Fb/read")


# --- page ------------------------------------------------------------------------------------


@pytest.mark.usefixtures("backend")
def test_guests_are_asked_to_sign_in() -> None:
    assert "Sign in to see notifications" in words(ok(page()))


@pytest.mark.usefixtures("signed_in")
def test_unread_first_with_plain_text_titles(backend: FakeBackend) -> None:
    at = ok(page())
    lines = [t.value for t in at.text]
    assert lines == [
        "New message about “<b>Keys</b>”.",
        "Someone claimed your found item “Red keys”.",
        "“Red keys” was marked as returned. The chat is closed.",
    ]
    assert "<b>Keys</b>" not in "".join(e.proto.body for e in at.get("html"))
    assert "2 unread." in words(at)
    assert [b.key for b in at.button if b.label == "Mark as read"] == [
        "read-new_message__b_u2__u1",
        "read-claim_received__b_u2",
    ]
    assert backend.last("GET", "/notifications")


@pytest.mark.usefixtures("signed_in")
def test_mark_one_as_read(backend: FakeBackend) -> None:
    at = ok(page())
    at = ok(next(b for b in at.button if b.key == "read-claim_received__b_u2").click().run())
    assert backend.last("POST", "/notifications/claim_received__b_u2/read")
    assert "1 unread." in words(at)


@pytest.mark.usefixtures("signed_in", "backend")
def test_mark_all_as_read() -> None:
    at = ok(next(b for b in page().button if b.label == "Mark all as read").click().run())
    assert "All notifications are marked as read." in words(at)
    assert "0 unread." in words(at)
    assert not [b for b in at.button if b.label in {"Mark all as read", "Mark as read"}]


@pytest.mark.usefixtures("signed_in")
@pytest.mark.parametrize(
    ("key", "marks"),
    [("open-new_message__b_u2__u1", True), ("open-item_returned__c_u2", False),
     ("open-claim_received__b_u2", True)],
)  # fmt: skip
def test_open_marks_read_and_navigates(backend: FakeBackend, key: str, marks: bool) -> None:
    ok(next(b for b in page().button if b.key == key).click().run())
    posts = [r for r in backend.requests if r.method == "POST"]
    assert bool(posts) is marks


@pytest.mark.usefixtures("signed_in")
@pytest.mark.parametrize("failing", ["open-claim_received__b_u2", "read-claim_received__b_u2",
                                     "all"])  # fmt: skip
def test_failed_marks_are_explained(backend: FakeBackend, failing: str) -> None:
    backend.fail["POST /notifications/claim_received__b_u2/read"] = error(
        503, "temporarily_unavailable"
    )
    backend.fail["POST /notifications/read-all"] = error(503, "temporarily_unavailable")
    at = page()
    if failing == "all":
        target = next(b for b in at.button if b.label == "Mark all as read")
    else:
        target = next(b for b in at.button if b.key == failing)
    assert "temporarily unavailable" in words(ok(target.click().run()))


@pytest.mark.usefixtures("signed_in")
def test_empty_state_and_refresh(backend: FakeBackend) -> None:
    backend.notes = []
    at = ok(page())
    assert "Nothing new" in words(at)
    assert not [b for b in at.button if b.label == "Mark all as read"]
    ok(next(b for b in at.button if b.label == "Refresh").click().run())


@pytest.mark.usefixtures("signed_in")
def test_load_error(backend: FakeBackend) -> None:
    backend.fail["GET /notifications"] = error(503, "temporarily_unavailable")
    assert "temporarily unavailable" in words(ok(page()))


# --- sidebar badge ---------------------------------------------------------------------------


def _sidebar_links(at: AppTest) -> list[str]:
    return [link.proto.label for link in at.sidebar.get("page_link")]


@pytest.mark.usefixtures("signed_in")
def test_the_badge_shows_the_unread_count(backend: FakeBackend) -> None:
    at = ok(AppTest.from_file(str(APP), default_timeout=TIMEOUT).run())
    assert "Notifications · 2 new" in _sidebar_links(at)
    assert backend.last("GET", "/notifications/unread-count")


@pytest.mark.usefixtures("signed_in")
def test_the_badge_survives_an_error(backend: FakeBackend) -> None:
    backend.fail["GET /notifications/unread-count"] = error(503, "temporarily_unavailable")
    at = ok(AppTest.from_file(str(APP), default_timeout=TIMEOUT).run())
    assert "Notifications" in _sidebar_links(at)


@pytest.mark.usefixtures("backend")
def test_guests_have_no_badge() -> None:
    at = ok(AppTest.from_file(str(APP), default_timeout=TIMEOUT).run())
    assert not [label for label in _sidebar_links(at) if label.startswith("Notifications")]
