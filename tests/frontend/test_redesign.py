"""The redesigned shell and pages: shared components, grouping, timelines and actions.

Every page is rendered by AppTest against the in-memory fake backend, so each button
checked here is shown to lead to a real backend call or a real navigation.
"""

from pathlib import Path
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_contracts.detections import DetectionResult
from findback_contracts.enums import DetectionStatus
from findback_contracts.items import ItemPublic
from findback_frontend import routes
from findback_frontend.streamlit_app import CURRENT_NAV_KEY, NAV_GROUPS, SIDEBAR_PAGES
from findback_frontend.ui.components import (
    FOOTER,
    crumbs,
    detection_boxes,
    detection_chips,
    photo_viewer,
    pill,
    timeline,
)
from findback_frontend.ui.theme import _CSS
from findback_frontend.views.claims import CLAIM_STEPS, claim_timeline
from tests.frontend.fake_backend import THUMB, FakeBackend, chat, claim, error, item, note

TIMEOUT = 30
APP = Path(__file__).resolve().parents[2] / "src" / "findback_frontend" / "streamlit_app.py"


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    fake = FakeBackend(
        items=[
            item("a", title="Black earbuds", type="lost"),
            item("b", title="Red keys", type="found"),
            item("c", title="Old umbrella", type="found", status="returned"),
        ],
        mine=["a", "c"],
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


def html(at: AppTest) -> str:
    return "".join(e.proto.body for e in at.get("html"))


def button(at: AppTest, label: str) -> Any:
    return next(b for b in at.button if b.label == label)


def labels(at: AppTest) -> list[str]:
    return [b.label for b in at.button]


def public(**fields: Any) -> ItemPublic:
    return ItemPublic.model_validate(item("x", **fields))


# --- components ------------------------------------------------------------------------


def test_crumbs_escape_text_and_mark_the_current_page() -> None:
    assert crumbs(()) == ""
    trail = crumbs(("My <b>activity</b>", "Claims"))
    assert "My &lt;b&gt;activity&lt;/b&gt;" in trail
    assert trail.endswith('<span class="here">Claims</span></div>')
    assert trail.count('class="sep"') == 1


@pytest.mark.parametrize(
    ("tone", "css"),
    [
        ("neutral", "tone-neutral"),
        ("info", "tone-info"),
        ("good", "tone-good"),
        ("bad", "tone-bad"),
    ],
)
def test_pills_escape_their_text_and_carry_a_tone(tone: Any, css: str) -> None:
    markup = pill("<i>x</i>", tone)
    assert css in markup
    assert "&lt;i&gt;x&lt;/i&gt;" in markup


def test_a_warning_pill_uses_the_default_amber_style() -> None:
    assert pill("Waiting", "warn") == '<span class="fb-pill inline ">Waiting</span>'


def test_timeline_marks_done_current_and_stopped_steps() -> None:
    steps = ("One", "Two", "Three")
    running = timeline(steps, 1)
    assert running.count('class="t done"') == 1
    assert running.count('class="t now"') == 1
    assert 'class="t stop"' not in running
    stopped = timeline(steps, 1, stopped=True)
    assert stopped.count('class="t stop"') == 1
    assert "✕" in stopped
    finished = timeline(steps, 3)
    assert finished.count('class="t done"') == 3
    assert "now" not in finished
    assert "&lt;" in timeline(("<b>",), 0)


@pytest.mark.parametrize(
    ("status", "reached", "stopped"),
    [("pending", 1, False), ("accepted", 2, False), ("rejected", 1, True)],
)
def test_claim_timeline_follows_the_backend_status(
    status: str, reached: int, stopped: bool
) -> None:
    from findback_contracts.enums import ClaimStatus

    assert claim_timeline(ClaimStatus(status)) == timeline(CLAIM_STEPS, reached, stopped=stopped)


def test_a_photo_viewer_without_a_thumbnail_draws_the_placeholder() -> None:
    viewer = photo_viewer(public())
    assert "fb-viewer" not in viewer
    assert "fb-box" not in viewer


def test_outlines_can_be_hidden_and_failed_detection_draws_nothing() -> None:
    found = DetectionResult.model_validate(
        {
            "status": "ok",
            "model": "yolox_tiny",
            "modelSha256": "0123456789ab",
            "latencyMs": 42,
            "objects": [
                {
                    "label": "backpack",
                    "confidence": 0.5,
                    "box": {"x": 0.1, "y": 0.1, "width": 0.2, "height": 0.2},
                }
            ],
        }
    )
    shown = photo_viewer(public(thumbnailDataUrl=THUMB, detection=found.model_dump(by_alias=True)))
    assert "fb-box" in shown
    hidden = photo_viewer(
        public(thumbnailDataUrl=THUMB, detection=found.model_dump(by_alias=True)),
        show_detections=False,
    )
    assert "fb-box" not in hidden
    assert "hints only" not in hidden
    failed = DetectionResult.model_validate({"status": DetectionStatus.UNAVAILABLE})
    assert detection_boxes(failed) == ""
    assert detection_chips(failed) == ""
    assert detection_boxes(None) == detection_chips(None) == ""


# --- shell -----------------------------------------------------------------------------


def test_button_labels_take_their_buttons_colour() -> None:
    """Regression (Chrome, 2026-12-17): the markdown text colour painted button labels.

    Primary buttons showed dark text on blue and the sidebar's "Sign out" was invisible.
    The label rule must come after the markdown rule so that it wins.
    """
    markdown = _CSS.index('[data-testid="stMarkdownContainer"] p, ')
    labels = _CSS.index('[data-testid^="stBaseButton"] [data-testid="stMarkdownContainer"] p')
    assert markdown < labels
    rule = _CSS[labels : _CSS.index("}", labels)]
    assert '[data-testid^="stBaseLinkButton"]' in rule
    assert rule.rstrip().endswith("color: inherit;")


def test_the_page_starts_below_the_collapsed_sidebar_button() -> None:
    """Regression (Chrome, 2026-12-17): the expand button covered the breadcrumb.

    The rule must come after the responsive paddings, which would otherwise win.
    """
    rule = '.stApp:has([data-testid="stExpandSidebarButton"]) [data-testid="stMainBlockContainer"]'
    start = _CSS.index(rule)
    assert start > _CSS.rindex("@media (max-width: 768px)")
    body = _CSS[start : _CSS.index("}", start)]
    assert "padding-top: 3.6rem;" in body


def test_stat_labels_wrap_inside_their_card() -> None:
    """Regression (Chrome, 2026-12-17): "UNREAD NOTIFICATIONS" ran past its card at 768 px."""
    assert ".fb-stat > div:last-child { min-width: 0; }" in _CSS
    label = _CSS[_CSS.index(".fb-stat .label {") :]
    assert "overflow-wrap: anywhere;" in label[: label.index("}")]
    narrow = _CSS[_CSS.index("@media (max-width: 1024px)") :]
    assert ".fb-stat { flex-direction: column;" in narrow[: narrow.index("@media", 10)]


def test_columns_stack_when_the_main_area_is_narrow() -> None:
    """Regression (Chrome, 2026-12-17): with the sidebar open at 768 px, columns stayed
    side by side in a 470 px main area and cut the filters."""
    assert '[data-testid="stMain"] { container-type: inline-size; }' in _CSS
    query = _CSS[_CSS.index("@container (max-width: 640px)") :]
    rule = query[: query.index("}") + 1]
    assert '[data-testid="stColumn"] { min-width: calc(100% - 1.5rem); }' in rule


def test_navigation_groups_list_each_page_once() -> None:
    assert [group for group, _ in NAV_GROUPS] == ["Discover", "My activity", "Trust & safety"]
    assert len(SIDEBAR_PAGES) == len(set(SIDEBAR_PAGES))
    assert routes.NOTIFICATIONS not in SIDEBAR_PAGES  # reached from the account box badge


@pytest.mark.usefixtures("backend")
def test_only_the_current_page_link_is_marked_as_current() -> None:
    at = ok(AppTest.from_file(str(APP), default_timeout=TIMEOUT).run())
    blocks = at.sidebar.children.values()
    marked = [block for block in blocks if getattr(block, "key", None) == CURRENT_NAV_KEY]
    assert len(marked) == 1
    assert [link.proto.label for link in marked[0].get("page_link")] == ["Dashboard"]
    assert len(at.sidebar.get("page_link")) == len(SIDEBAR_PAGES)  # every link still shown


def test_the_current_page_style_targets_the_marked_link() -> None:
    """Streamlit sets no aria-current on page links (seen in Chrome, 2026-12-17)."""
    assert "aria-current" not in _CSS
    assert f'.st-key-{CURRENT_NAV_KEY} [data-testid="stPageLink-NavLink"] {{' in _CSS


@pytest.mark.usefixtures("backend")
def test_the_shell_shows_group_labels_and_the_footer() -> None:
    at = ok(AppTest.from_file(str(APP), default_timeout=TIMEOUT).run())
    page = html(at)
    for group, _ in NAV_GROUPS:
        assert f'<div class="fb-side-label">{group.replace("&", "&amp;")}</div>' in page
    assert FOOTER in page


# --- dashboard -------------------------------------------------------------------------


@pytest.mark.usefixtures("signed_in")
def test_the_dashboard_summarises_my_activity_with_working_shortcuts(
    backend: FakeBackend,
) -> None:
    backend.received = [claim("k1", "a"), claim("k2", "a", status="accepted")]
    backend.my_claims = [claim("k3", "b", status="accepted")]
    backend.notes = [note("claim_received__k1", "claim_received", "k1")]
    at = ok(view("dashboard"))
    page = html(at)
    assert "Your activity" in page
    assert backend.last("GET", "/notifications/unread-count")
    keys = [b.key for b in at.button]
    assert {"dash-posts", "dash-claims", "dash-chats", "dash-notes"} <= set(keys)


@pytest.mark.parametrize(
    ("key", "page"),
    [
        ("dash-posts", routes.MY_POSTS),
        ("dash-claims", routes.CLAIMS),
        ("dash-chats", routes.CHATS),
        ("dash-notes", routes.NOTIFICATIONS),
    ],
)
@pytest.mark.usefixtures("signed_in", "backend")
def test_dashboard_shortcuts_navigate(monkeypatch: pytest.MonkeyPatch, key: str, page: str) -> None:
    gone: list[str] = []
    monkeypatch.setattr(routes, "go", lambda name, *_: gone.append(name))
    at = ok(view("dashboard"))
    next(b for b in at.button if b.key == key).click().run()
    assert gone == [page]


@pytest.mark.usefixtures("backend")
def test_guests_see_no_activity_panel() -> None:
    at = ok(view("dashboard"))
    assert "Your activity" not in html(at)
    assert not [b for b in at.button if (b.key or "").startswith("dash-")]


@pytest.mark.usefixtures("signed_in")
def test_an_activity_error_hides_only_the_panel(backend: FakeBackend) -> None:
    backend.fail["GET /claims"] = error(503, "temporarily_unavailable")
    at = ok(view("dashboard"))
    assert "Your activity" not in html(at)
    assert "FindBack at a glance" in html(at)


# --- claims ----------------------------------------------------------------------------


@pytest.mark.usefixtures("signed_in")
def test_keeping_a_claim_pending_sends_nothing(backend: FakeBackend) -> None:
    backend.received = [claim("c1", "b", claimantName="Omar")]
    at = ok(button(view("claims"), "Decline").click().run())
    at = ok(button(at, "Keep it pending").click().run())
    assert not [r for r in backend.requests if r.url.path.endswith("/decision")]
    assert "Yes, decline" not in labels(at)
    assert "Decline" in labels(at)


@pytest.mark.usefixtures("signed_in")
def test_claim_cards_show_their_progress(backend: FakeBackend) -> None:
    backend.received = [claim("c1", "b")]
    backend.my_claims = [claim("c2", "a", status="rejected")]
    page = html(ok(view("claims")))
    assert page.count('class="fb-timeline"') == 2
    assert 'class="t stop"' in page
    assert "Received · 1 waiting" in [t.label for t in ok(view("claims")).tabs]


# --- notifications ---------------------------------------------------------------------


@pytest.mark.usefixtures("signed_in")
def test_notifications_are_grouped_and_labelled_by_kind(backend: FakeBackend) -> None:
    backend.notes = [
        note("claim_rejected__k1", "claim_rejected", "k1"),
        note("item_returned__c_u2", "item_returned", "c_u2", read=True),
    ]
    page = html(ok(view("notifications")))
    assert page.index('class="fb-group">New<') < page.index('class="fb-group">Earlier<')
    assert "tone-bad" in page
    assert "Claim declined" in page
    assert "tone-good" in page
    assert "Returned" in page
    assert page.count('class="fb-dot"') == 1


@pytest.mark.usefixtures("signed_in")
def test_read_notifications_alone_have_no_group_headings(backend: FakeBackend) -> None:
    backend.notes = [note("new_message__b", "new_message", "b", read=True)]
    page = html(ok(view("notifications")))
    assert "fb-group" not in page
    assert "fb-dot" not in page


# --- my posts --------------------------------------------------------------------------


@pytest.mark.usefixtures("signed_in")
def test_my_posts_split_open_and_returned_with_counts(backend: FakeBackend) -> None:
    backend.received = [claim("k1", "a")]
    at = ok(view("my_posts"))
    assert [t.label for t in at.tabs] == ["Open · 1", "Returned · 1"]
    page = html(at)
    assert "1 open" in page
    assert "1 returned" in page
    assert "1 claim(s) waiting" in page
    assert "Mark returned" in labels(at)  # only the open post can be closed


@pytest.mark.usefixtures("signed_in")
def test_with_no_posts_the_empty_state_leads_to_the_report_form(
    backend: FakeBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend.mine = []
    gone: list[str] = []
    monkeypatch.setattr(routes, "go", lambda name, *_: gone.append(name))
    ok(button(ok(view("my_posts")), "Report a lost or found item").click().run())
    assert gone == [routes.REPORT]


# --- browse ----------------------------------------------------------------------------


def test_clear_filters_restores_the_default_search(backend: FakeBackend) -> None:
    at = view("browse")
    at.text_input[0].input("nothing like this")
    at.selectbox[1].select("Returned")
    at.run()
    assert "Nothing matches these filters" in html(ok(at))
    assert backend.last("GET", "/items").url.params["status"] == "returned"
    at = ok(button(at, "Clear filters").click().run())
    params = backend.last("GET", "/items").url.params
    assert "queryText" not in params
    assert "status" not in params  # the default: open items only
    assert at.text_input[0].value == ""
    assert "2 item(s) found" in [c.value for c in at.caption]


@pytest.mark.usefixtures("backend")
def test_an_empty_search_offers_to_report(monkeypatch: pytest.MonkeyPatch) -> None:
    gone: list[str] = []
    monkeypatch.setattr(routes, "go", lambda name, *_: gone.append(name))
    at = view("browse")
    at.text_input[0].input("nothing like this").run()
    ok(button(at, "Report a lost or found item").click().run())
    assert gone == [routes.REPORT]


# --- chats -----------------------------------------------------------------------------


@pytest.mark.usefixtures("signed_in")
@pytest.mark.parametrize(
    ("status", "tone", "stopped"),
    [("open", "tone-good", False), ("blocked", "tone-bad", True), ("closed", "tone-info", False)],
)
def test_a_chat_shows_its_status_and_hand_over_progress(
    backend: FakeBackend, status: str, tone: str, stopped: bool
) -> None:
    backend.items = [item("b", title="Red keys", type="found")]
    backend.chats = [chat("b_u2", itemTitle="Red keys", status=status)]

    def script() -> None:
        from findback_frontend.views import chats

        chats.render()

    at = AppTest.from_function(script, default_timeout=TIMEOUT)
    at.query_params[routes.ITEM_QUERY] = "b_u2"
    page = html(ok(at.run()))
    assert tone in page
    assert 'class="fb-timeline"' in page
    assert ('class="t stop"' in page) is stopped
