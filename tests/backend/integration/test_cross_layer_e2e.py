"""Cross-layer end-to-end flow: frontend client and pages -> real app -> emulators (Phase 11).

Needs ``--only firestore,auth``. ``test_api_e2e_sessions.py`` proves the HTTP API with
real sessions; this suite drives the same app through the *frontend's* ``FindBackApi``
and renders every Streamlit page against it, so the contracts, the client and the views
are checked together with no fake in between.

The client reaches the app in-process: an ``httpx.MockTransport`` hands each request to
the shared ``TestClient`` (no sockets, loopback emulators only). Sessions come from the
real dev login on the Auth emulator (``_sessions.dev_sign_in``). Tokens, tickets, claim
answers and private details are never printed: assertion messages show only codes.
"""

import importlib
import uuid
from collections.abc import Callable, Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from google.cloud import firestore
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_backend.main import create_app
from findback_backend.settings import Environment
from findback_contracts.enums import (
    ChatStatus,
    ClaimDecision,
    ClaimStatus,
    DetectorStatus,
    FirestoreStatus,
    ItemCategory,
    ItemStatus,
    ItemType,
    NotificationType,
    PhotoCheckResult,
    ProviderStatus,
    ReportTargetType,
)
from findback_contracts.items import ItemCreateRequest
from findback_contracts.search import ItemSearchFilters
from findback_frontend.api_client import ApiError, FindBackApi
from findback_frontend.config import FrontendConfig
from findback_frontend.views.report import QUESTIONS_KEY
from tests._factories import settings_for
from tests.backend.integration._sessions import (
    FRONTEND,
    auth_emulator,
    clears_session_cookie,
    complete_logout,
    dev_sign_in,
    next_second,
)
from tests.fakes.images import encoded, photo

pytestmark = pytest.mark.integration
__all__ = ["auth_emulator"]  # the fixture, imported for pytest

APP_URL = "http://testserver"  # the TestClient's own base URL
TIMEOUT = 30
PAGES = (
    "dashboard",
    "browse",
    "item_detail",
    "report",
    "matches",
    "my_posts",
    "claims",
    "chats",
    "notifications",
    "privacy",
    "diagnostics",
)
QUESTION = "What is on the keychain?"
ANSWER = "A red star"
PRIVATE_DETAILS = "A red star keychain"
DROPPED = {"host", "content-length"}  # recomputed by the TestClient
UNSAFE_REPLY = {"content-length", "content-encoding", "transfer-encoding"}


@pytest.fixture
def client(auth_emulator: None, db: firestore.Client) -> Iterator[TestClient]:
    del auth_emulator, db  # both emulators are reset; the app builds its own clients
    with TestClient(create_app(settings_for(Environment.TEST)), follow_redirects=False) as c:
        yield c


def in_process(client: TestClient) -> httpx.MockTransport:
    """Send the frontend client's requests to the real app without opening a socket."""

    def forward(request: httpx.Request) -> httpx.Response:
        headers = [(k, v) for k, v in request.headers.multi_items() if k.lower() not in DROPPED]
        reply = client.request(
            request.method,
            request.url.raw_path.decode("ascii"),
            headers=headers,
            content=request.read(),
        )
        client.cookies.clear()  # the frontend sends its session as a bearer token only
        kept = [(k, v) for k, v in reply.headers.multi_items() if k.lower() not in UNSAFE_REPLY]
        return httpx.Response(reply.status_code, headers=kept, content=reply.content)

    return httpx.MockTransport(forward)


@pytest.fixture
def connect(client: TestClient) -> Callable[[str | None], FindBackApi]:
    transport = in_process(client)
    return lambda token: FindBackApi(APP_URL, token, transport=transport)


def key() -> str:
    return str(uuid.uuid4())


def refused(call: Callable[[], object]) -> tuple[int, str]:
    with pytest.raises(ApiError) as caught:
        call()
    return caught.value.status, caught.value.code


def kinds(api: FindBackApi) -> list[NotificationType]:
    return [n.type for n in api.notifications()]


def found_item(title: str, **photo_fields: str) -> ItemCreateRequest:
    return ItemCreateRequest(
        type=ItemType.FOUND,
        title=title,
        category=ItemCategory.BAGS,
        color="blue",
        description="Found near the library.",
        campus_area="Library",
        date="2026-12-14",
        questions=[QUESTION],
        expected_details=PRIVATE_DETAILS,
        **photo_fields,
    )


def render(
    monkeypatch: pytest.MonkeyPatch,
    connect: Callable[[str | None], FindBackApi],
    token: str | None,
    page: str,
    **query: str,
) -> AppTest:
    """Render one page as ``token``'s user, talking to the real app."""

    def factory(config: FrontendConfig, sent: str | None) -> FindBackApi:
        del config
        return connect(sent)

    monkeypatch.setattr(session, "client_factory", factory)
    monkeypatch.setattr(session, "session_token", lambda: token)

    def script(module: str) -> None:
        import importlib  # AppTest runs the function's source on its own

        importlib.import_module(module).render()

    at = AppTest.from_function(
        script, args=(f"findback_frontend.views.{page}",), default_timeout=TIMEOUT
    )
    for name, value in query.items():
        at.query_params[name] = value
    at.run()
    assert not at.exception, (page, [str(e.value)[:200] for e in at.exception])
    assert not at.error, (page, [str(e.value) for e in at.error])
    return at


def test_every_page_module_exists() -> None:
    """Guard the page list below against a renamed or added view."""
    for page in PAGES:
        assert callable(importlib.import_module(f"findback_frontend.views.{page}").render)


def test_full_workflow_through_the_frontend_client(
    client: TestClient,
    db: firestore.Client,
    connect: Callable[[str | None], FindBackApi],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Finder and claimant sign in through the real dev login; a guest has no session.
    finder_token = dev_sign_in(client, "Amine", "amine@example.edu")
    claimant_token = dev_sign_in(client, "Sara", "sara@example.edu")
    finder, claimant, guest = connect(finder_token), connect(claimant_token), connect(None)
    assert guest.healthy()
    assert finder.signed_in
    assert claimant.signed_in
    assert not guest.signed_in
    assert finder.me().uid != claimant.me().uid

    # 2. Photo check -> blur -> approval, then a found item carrying the approved thumbnail.
    picture = encoded(photo())
    check = finder.check_photo(picture, "bag.jpg", "image/jpeg")
    assert check.result in set(PhotoCheckResult)
    assert check.check_token
    approved = finder.redact_photo(picture, "bag.jpg", "image/jpeg", check.check_token, [])
    assert approved.thumbnail_data_url.startswith("data:image/jpeg;base64,")
    item_id = finder.create_item(
        found_item(
            "Blue backpack",
            thumbnail_data_url=approved.thumbnail_data_url,
            approval_token=approved.approval_token,
        ),
        key(),
    )

    # 3. Anyone browses it and opens its details; the private details stay with the finder.
    assert [i.id for i in guest.list_items(ItemSearchFilters(type=ItemType.FOUND))] == [item_id]
    public = guest.get_item(item_id)
    assert public.title == "Blue backpack"
    assert public.questions == [QUESTION]
    assert public.thumbnail_data_url == approved.thumbnail_data_url
    assert PRIVATE_DETAILS not in public.model_dump_json()
    assert finder.item_secret(item_id).expected_details == PRIVATE_DETAILS
    assert refused(lambda: claimant.item_secret(item_id)) == (404, "not_found")
    assert [i.id for i in finder.my_items()] == [item_id]

    # 4. The claimant answers the question; the finder is told and sees the answer.
    claim_id = claimant.submit_claim(item_id, [ANSWER], key())
    assert kinds(finder) == [NotificationType.CLAIM_RECEIVED]
    assert finder.unread_count() == 1
    received = finder.claims_received()
    assert [c.id for c in received] == [claim_id]
    assert received[0].answers == [ANSWER]
    assert [c.status for c in claimant.my_claims()] == [ClaimStatus.PENDING]
    # The claimant's own view never carries the finder's private details.
    assert PRIVATE_DETAILS not in claimant.my_claims()[0].model_dump_json()

    # 5. The finder accepts; the claimant is told and a chat opens for both.
    decided = finder.decide_claim(claim_id, ClaimDecision.ACCEPTED, key())
    assert decided.status == ClaimStatus.ACCEPTED
    assert kinds(claimant) == [NotificationType.CLAIM_ACCEPTED]
    chat_id = claimant.list_chats()[0].id
    assert [c.id for c in finder.list_chats()] == [chat_id]
    assert finder.get_chat(chat_id).status == ChatStatus.OPEN

    # 6. They exchange messages; each side reads the other's.
    claimant.send_message(chat_id, "Hi, it is mine", key())
    finder.send_message(chat_id, "Meet at the library at noon?", key())
    texts = [m.text for m in claimant.chat_messages(chat_id).messages]
    assert texts == ["Hi, it is mine", "Meet at the library at noon?"]
    assert NotificationType.NEW_MESSAGE in kinds(finder)
    assert NotificationType.NEW_MESSAGE in kinds(claimant)

    # 7. A chat can be reported; the report is stored, create-only.
    report_id = claimant.report(ReportTargetType.CHAT, chat_id, "Testing the report flow", key())
    report = db.collection("reports").document(report_id).get().to_dict()
    assert report is not None
    assert (report["targetType"], report["targetId"]) == ("chat", chat_id)
    assert report["reporterUid"] == claimant.me().uid

    # 8. The finder returns the item through the chat: item returned, chat closed.
    assert finder.return_through_chat(chat_id, key()).status == ChatStatus.CLOSED
    assert guest.get_item(item_id).status == ItemStatus.RETURNED
    assert claimant.get_chat(chat_id).status == ChatStatus.CLOSED
    assert NotificationType.ITEM_RETURNED in kinds(claimant)
    assert refused(lambda: claimant.send_message(chat_id, "Thanks!", key()))[0] == 409

    # 9. A second claim; this time the claimant blocks the chat.
    second_item = finder.create_item(found_item("Black wallet"), key())
    second_claim = claimant.submit_claim(second_item, [ANSWER], key())
    finder.decide_claim(second_claim, ClaimDecision.ACCEPTED, key())
    blocked_id = next(c.id for c in claimant.list_chats() if c.id != chat_id)
    assert claimant.block_chat(blocked_id, key()).status == ChatStatus.BLOCKED
    assert finder.get_chat(blocked_id).status == ChatStatus.BLOCKED
    assert refused(lambda: finder.send_message(blocked_id, "Hello?", key())) == (
        409,
        "invalid_state",
    )
    assert NotificationType.CHAT_BLOCKED in kinds(finder)

    # 10. Every page renders for a guest and for both users against the real app.
    for token in (None, finder_token, claimant_token):
        for page in PAGES:
            query = {"id": chat_id} if page == "chats" else {}
            if page in {"item_detail", "matches"}:
                query = {"id": item_id}
            render(monkeypatch, connect, token, page, **query)
    item_page = render(monkeypatch, connect, None, "item_detail", id=item_id)
    shown = [str(getattr(e, "value", "")) for e in item_page.get("markdown")]
    shown += [e.proto.body for e in item_page.get("html")]  # the title is escaped HTML
    assert any("Blue backpack" in text for text in shown)
    assert not any(PRIVATE_DETAILS in text for text in shown)

    # 11. Notifications: read one, then all; the unread count follows.
    unread = finder.unread_count()
    assert unread >= 2
    first = finder.notifications()[0]
    assert finder.mark_notification_read(first.id).read
    assert finder.unread_count() == unread - 1
    assert finder.mark_all_notifications_read() == 0
    assert finder.unread_count() == 0
    assert all(n.read for n in finder.notifications())

    # 12. Logout revokes the session (after the sign-in second: validSince resolution).
    next_second()
    ticket = claimant.logout()
    done = complete_logout(client, ticket)
    assert done.status_code == 303
    assert done.headers["location"] == f"{FRONTEND}/"
    assert clears_session_cookie(done)
    assert refused(claimant.me) == (401, "unauthenticated")
    assert refused(claimant.notifications)[0] == 401
    assert finder.me().uid  # the other user's session is untouched


def test_diagnostics_against_the_real_backend(
    client: TestClient,
    connect: Callable[[str | None], FindBackApi],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D9 on the emulators: Firestore is reachable, no AI or detection is switched on."""
    token = dev_sign_in(client, "Amine", "amine@example.edu")
    report = connect(token).diagnostics()
    assert report is not None
    assert report.firestore is FirestoreStatus.REACHABLE
    assert (report.local_ai, report.cloud_ai) == (ProviderStatus.OFF, ProviderStatus.OFF)
    assert report.detection is DetectorStatus.UNAVAILABLE
    assert refused(connect(None).diagnostics) == (401, "unauthenticated")

    page = render(monkeypatch, connect, token, "diagnostics")
    assert [e.value for e in page.success] == ["Everything that is switched on is working."]
    cards = "".join(e.proto.body for e in page.get("html"))
    assert "Firestore" in cards
    assert "● Reachable" in cards
    for hidden in ("demo-findback", "127.0.0.1", "8080", "9099"):
        assert hidden not in cards


def test_report_page_suggests_questions_and_publishes_them(
    client: TestClient,
    connect: Callable[[str | None], FindBackApi],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The report page's suggestions come from the real endpoint (static, no AI here)."""
    token = dev_sign_in(client, "Amine", "amine@example.edu")
    at = render(monkeypatch, connect, token, "report")
    labels = {"Title": "Red umbrella", "Colour": "Red", "Campus area": "Library entrance"}
    for field in at.text_input:
        field.set_value(labels.get(field.label, ""))
    at.text_area[0].set_value("Red folding umbrella.")
    at.text_area[1].set_value(PRIVATE_DETAILS)
    press(at, "Suggest ownership questions")
    suggested = [q for q in (at.text_area(key=QUESTIONS_KEY).value or "").splitlines() if q]
    assert suggested  # the server's static templates when no local AI answers
    assert not connect(token).my_items()  # suggesting never publishes

    press(at, "Publish report")
    [item] = connect(token).my_items()
    assert item.title == "Red umbrella"
    assert item.questions == suggested
    assert PRIVATE_DETAILS not in item.model_dump_json()
    assert connect(token).item_secret(item.id).expected_details == PRIVATE_DETAILS


def press(at: AppTest, label: str) -> None:
    next(b for b in at.button if b.label == label).click()
    at.run()
    assert not at.exception, [str(e.value)[:200] for e in at.exception]
    assert not at.error, [str(e.value) for e in at.error]
