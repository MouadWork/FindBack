"""Every page, rendered by Streamlit's AppTest against the in-memory fake backend."""

import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from tests.frontend.fake_backend import THUMB, FakeBackend, auth_links, error, item, published

APP = Path(__file__).resolve().parents[2] / "src" / "findback_frontend" / "streamlit_app.py"
TIMEOUT = 30


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    fake = FakeBackend(
        items=[
            item("a", title="Black earbuds", type="lost", category="electronics"),
            item("b", title="Red keys", type="found"),
            item("c", title="Old umbrella", type="found", status="returned"),
        ]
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


def app() -> AppTest:
    return AppTest.from_file(str(APP), default_timeout=TIMEOUT).run()


def texts(at: AppTest) -> list[str]:
    return [element.value for element in at.text]


def html(at: AppTest) -> str:
    return "".join(element.proto.body for element in at.get("html"))


def button(at: AppTest, label: str) -> Any:
    return next(b for b in at.button if b.label == label)


def no_exceptions(at: AppTest) -> AppTest:
    assert not at.exception, [e.value for e in at.exception]
    return at


# --- app shell and dashboard -----------------------------------------------------------


def test_dashboard_shows_real_counts_and_recent_items(backend: FakeBackend) -> None:
    at = no_exceptions(app())
    page = html(at)
    assert "Open lost reports" in page
    assert "Returned to owner" in page
    assert page.count('class="fb-card"') == 3
    assert "Black earbuds" in page
    assert backend.last("GET", "/items").url.params["status"] == "all"
    assert "Browsing as a guest" in [c.value for c in at.caption]


@pytest.mark.usefixtures("backend")
def test_dashboard_counts_are_the_api_numbers() -> None:
    page = html(no_exceptions(app()))
    values = [part.split("<")[0] for part in page.split('class="value">')[1:]]
    assert values == ["1", "1", "1", "3"]


def test_user_text_is_escaped_in_cards(backend: FakeBackend) -> None:
    backend.items = [item("x", title="<script>alert(1)</script>", description="<b>bold</b>")]
    page = html(no_exceptions(app()))
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page
    assert "&lt;b&gt;bold" in page


def test_cards_show_only_safe_thumbnails_and_a_demo_badge(backend: FakeBackend) -> None:
    backend.items = [
        item("x", thumbnailDataUrl=THUMB, ownerName="[Demo] Sara"),
        item("y", thumbnailDataUrl="javascript:alert(1)"),
    ]
    page = html(no_exceptions(app()))
    assert THUMB in page
    assert "javascript:" not in page
    assert page.count("Demo data") == 1


def test_an_empty_dashboard_invites_the_first_report(backend: FakeBackend) -> None:
    backend.items = []
    assert "No items have been posted yet" in html(no_exceptions(app()))


def test_a_full_list_is_labelled_as_capped(backend: FakeBackend) -> None:
    backend.items = [item(str(n)) for n in range(100)]
    captions = [c.value for c in no_exceptions(app()).caption]
    assert any("newest 100 posts" in caption for caption in captions)


def test_an_offline_backend_is_shown_plainly(backend: FakeBackend) -> None:
    backend.down = True
    at = no_exceptions(app())
    assert {e.value for e in at.error} == {
        "Server unreachable",
        "The FindBack server cannot be reached right now. Please try again in a moment.",
    }
    for message in at.error:
        assert "backend" not in message.value.lower()  # the same text is shown in production


@pytest.mark.usefixtures("backend")
def test_dashboard_buttons_open_the_other_pages() -> None:
    at = app()
    button(at, "Browse all items").click().run()
    assert "item(s) found" in " ".join(c.value for c in no_exceptions(at).caption)
    at = app()
    button(at, "Report a lost item").click().run()
    assert auth_links(no_exceptions(at))
    at = app()
    button(at, "View details").click().run()
    assert "Library" in texts(no_exceptions(at))
    assert at.query_params["id"] == "a"


@pytest.mark.usefixtures("backend")
def test_failed_sign_in_and_sign_out_are_reported() -> None:
    at = AppTest.from_file(str(APP), default_timeout=TIMEOUT)
    at.query_params["signin"] = "failed"
    at.query_params["signout"] = "failed"
    errors = [e.value for e in no_exceptions(at.run()).error]
    assert "Sign-in failed. Please try again." in errors
    assert "Sign-out could not be completed. Please try again." in errors


@pytest.mark.usefixtures("backend", "signed_in")
def test_the_sidebar_shows_the_signed_in_user_and_signs_out() -> None:
    at = no_exceptions(app())
    assert "<b>Prof Demo</b>" in html(at)
    button(at, "Sign out").click().run()
    page = html(no_exceptions(at))
    # One click: the page goes on to the backend's last step by itself, once, in this tab.
    (leaving,) = [e.proto for e in at.get("html") if "logout/complete" in e.proto.body]
    assert leaving.unsafe_allow_javascript
    assert "window.location.replace(" in leaving.body
    assert "if (!window.findbackLeaving)" in leaving.body  # a ticket works only once
    assert leaving.body.count("logout/complete?ticket=ticket-1") == 2  # the script and a link
    assert "Signing you out…" in [c.value for c in at.caption]
    assert "Prof Demo" not in page
    assert "Welcome back" not in page
    assert "Sign out" not in [b.label for b in at.button]
    assert not at.get("link_button")  # a new tab would leave this one stale (U4)


@pytest.mark.usefixtures("backend")
def test_only_the_sign_out_step_runs_a_script() -> None:
    assert not [e for e in app().get("html") if e.proto.unsafe_allow_javascript]


def test_an_address_can_never_leave_the_sign_out_script(monkeypatch: pytest.MonkeyPatch) -> None:
    from findback_frontend.ui import components

    shown: list[str] = []
    monkeypatch.setattr(
        components, "st", SimpleNamespace(html=lambda body, **_options: shown.append(body))
    )
    components.leave_for("Continue", 'https://x.example/?t="</script><b>', icon="")
    assert shown[0].count("</script>") == 1  # only the script's own end
    assert "<b>" not in shown[0]


@pytest.mark.usefixtures("signed_in")
def test_a_refused_logout_is_explained(
    backend: FakeBackend,
) -> None:
    backend.fail["POST /auth/logout"] = error(503, "temporarily_unavailable")
    at = app()
    button(at, "Sign out").click().run()
    assert "A service is temporarily unavailable. Please try again." in [
        c.value for c in no_exceptions(at).caption
    ]


@pytest.mark.usefixtures("signed_in")
def test_an_expired_session_offers_sign_in_again(
    backend: FakeBackend,
) -> None:
    backend.user = None
    at = no_exceptions(app())
    assert "Your sign-in has ended. Please sign in again." in [c.value for c in at.caption]
    assert "Sign out" not in [b.label for b in at.button]


@pytest.mark.usefixtures("signed_in")
def test_an_expired_session_sees_the_welcome_page_not_a_dashboard(backend: FakeBackend) -> None:
    """Regression (2026-12-23): any cookie, even a refused one, got "Welcome back"."""
    at = no_exceptions(app())
    assert "Welcome back, Prof" in html(at)
    backend.user = None  # the session ends while the page is open
    page = html(no_exceptions(at.run()))
    assert "Welcome back" not in page
    assert "Lost &amp; found, anywhere" in page
    backend.user = "Prof Demo"  # the server decides again on every run
    assert "Welcome back, Prof" in html(no_exceptions(at.run()))


@pytest.mark.usefixtures("signed_in")
def test_a_demo_person_is_greeted_by_name(backend: FakeBackend) -> None:
    backend.user = "[Demo] Sara (student)"
    page = html(no_exceptions(app()))
    assert "Welcome back, Sara" in page
    assert '<div class="fb-avatar">S</div>' in page


@pytest.mark.usefixtures("signed_in")
def test_a_server_problem_is_not_an_ended_session(backend: FakeBackend) -> None:
    backend.fail["GET /me"] = error(503, "temporarily_unavailable")
    at = no_exceptions(app())
    assert "Your sign-in has ended. Please sign in again." not in [c.value for c in at.caption]
    assert "Welcome back" in html(at)


# --- browse -----------------------------------------------------------------------------


def test_browse_sends_the_filters_to_the_backend(backend: FakeBackend) -> None:
    at = view("browse")
    assert "2 item(s) found" in [c.value for c in no_exceptions(at).caption]
    at.text_input[0].input("earbuds")
    at.selectbox[0].select("💻 Electronics")
    at.run()
    params = backend.last("GET", "/items").url.params
    assert (params["queryText"], params["category"]) == ("earbuds", "electronics")
    assert "1 item(s) found" in [c.value for c in no_exceptions(at).caption]


def test_browse_can_show_returned_items_and_one_type(backend: FakeBackend) -> None:
    at = view("browse")
    at.selectbox[1].select("Returned")
    segmented: Any = at.get("button_group")[0]
    segmented.set_value("Found")
    at.text_input[1].input("Library")
    at.run()
    params = backend.last("GET", "/items").url.params
    assert (params["status"], params["type"], params["campusArea"]) == (
        "returned",
        "found",
        "Library",
    )
    assert "Old umbrella" in html(no_exceptions(at))


@pytest.mark.usefixtures("backend")
def test_browse_explains_an_empty_result() -> None:
    at = view("browse")
    at.text_input[0].input("nothing like this").run()
    assert "Nothing matches these filters" in html(no_exceptions(at))


def test_browse_shows_backend_errors(backend: FakeBackend) -> None:
    backend.fail["GET /items"] = error(429, "rate_limited")
    assert [e.value for e in view("browse").error] == [
        "Too many requests. Please wait a minute. AI features also have a daily limit per person."
    ]


@pytest.mark.usefixtures("backend")
def test_browse_refuses_filters_the_contract_rejects(monkeypatch: pytest.MonkeyPatch) -> None:
    import findback_frontend.views.browse as browse

    def refuse(**_fields: object) -> None:
        raise ValueError("bad filter")

    monkeypatch.setattr(browse, "ItemSearchFilters", refuse)
    at = view("browse")
    assert [w.value for w in at.warning] == ["These filters are not valid."]


# --- item details and matches -----------------------------------------------------------


def test_item_details_show_public_fields_only(backend: FakeBackend) -> None:
    asked = {"questions": ["What is engraved on it?"], "ownerName": "Sara"}
    backend.items[1] |= asked  # found
    at = no_exceptions(view("item_detail", id="b"))
    assert "Red keys" in html(at)
    assert {"Red", "Library", "Sara", "• What is engraved on it?"} <= set(texts(at))
    backend.items[0] |= asked  # lost: nobody can claim it, so nobody is asked
    at = no_exceptions(view("item_detail", id="a"))
    assert "• What is engraved on it?" not in texts(at)


def test_item_details_without_owner_or_date(backend: FakeBackend) -> None:
    backend.items[0] |= {"ownerName": "", "createdAt": 0}
    at = no_exceptions(view("item_detail", id="a"))
    assert "Sara" not in texts(at)
    assert not any("Posted on" in c.value for c in at.caption)


@pytest.mark.usefixtures("backend")
def test_item_details_need_an_id() -> None:
    at = no_exceptions(view("item_detail"))
    assert "Pick an item on the Browse page" in html(at)


@pytest.mark.usefixtures("backend")
def test_a_missing_item_is_explained() -> None:
    at = view("item_detail", id="zzz")
    assert [e.value for e in at.error] == ["This item does not exist or was removed."]


def test_matching_unavailable_is_said_plainly(backend: FakeBackend) -> None:
    backend.matches = error(503, "matching_unavailable")
    at = view("item_detail", id="a")
    button(at, "Find possible matches").click().run()
    warnings = [w.value for w in no_exceptions(at).warning]
    assert warnings == [
        "The AI check is unavailable on this server right now. No result is guessed or invented."
    ]
    assert "Compare details (no AI)" in html(at)
    assert not asked(backend, "GET", "/items/a/matches/simple")  # never run in its place


def test_other_matching_errors_are_shown(backend: FakeBackend) -> None:
    backend.matches = error(429, "rate_limited")
    at = view("item_detail", id="a")
    button(at, "Find possible matches").click().run()
    assert [e.value for e in at.error] == [
        "Too many requests. Please wait a minute. AI features also have a daily limit per person."
    ]


@pytest.mark.usefixtures("backend")
def test_no_candidates_is_not_an_error() -> None:
    at = view("item_detail", id="a")
    button(at, "Find possible matches").click().run()
    assert "No open post of the opposite type" in html(no_exceptions(at))


def test_ranked_matches_show_only_what_the_backend_returned(backend: FakeBackend) -> None:
    backend.matches = {
        "matches": [
            {"itemId": "b", "tier": "strong", "reason": "Same colour", "differences": "None"},
            {"itemId": "c", "tier": "weak"},
        ],
        "source": "LOCAL_SERVER",
        "model": "test-model",
    }
    at = view("item_detail", id="a")
    button(at, "Find possible matches").click().run()
    no_exceptions(at)
    assert "Rated by test-model" in [c.value for c in at.caption]
    assert {"Same colour", "None"} <= set(texts(at))
    labels = [m.value for m in at.markdown]
    assert "**Strong match**" in labels
    assert "**Weak match**" in labels


HYBRID_MATCH = {
    "itemId": "b",
    "tier": "possible",
    "likelihood": 6,
    "details": {
        "itemId": "b",
        "title": "<i>Black</i> earbuds",
        "score": 9,
        "sameCategory": True,
        "sharedWords": ["earbuds"],
        "sameColor": False,
        "daysAfterLoss": 1,
        "datesFit": True,
    },
}


def test_a_hybrid_match_is_explained_by_the_comparison_only(backend: FakeBackend) -> None:
    backend.matches = {
        "method": "hybrid_ai_check",
        "matches": [HYBRID_MATCH],
        "source": "LOCAL_SERVER",
        "model": "qwen2.5:1.5b",
    }
    at = view("item_detail", id="a")
    button(at, "Find possible matches").click().run()
    no_exceptions(at)
    captions = [c.value for c in at.caption]
    assert "AI rating: 6 out of 10" in captions
    assert "Rated by qwen2.5:1.5b" in captions
    assert "**Possible match**" in [m.value for m in at.markdown]
    shown = "\n".join(texts(at))
    assert "✓ Same category" in shown
    assert "✓ Both mention: earbuds" in shown
    assert "✗ Different colour" in shown
    assert "&lt;i&gt;Black&lt;/i&gt; earbuds" in html(at)  # the title is escaped
    assert "##### AI check of the compared posts" in [m.value for m in at.markdown]


MATCH_CONSENT = "Allow cloud AI help for this check"


def test_the_ai_check_stays_on_the_server_without_consent(backend: FakeBackend) -> None:
    at = view("item_detail", id="a")
    button(at, "Find possible matches").click().run()
    assert json.loads(backend.last("POST", "/items/a/matches").content) == {"cloudConsent": False}


def test_consent_covers_one_ai_check_only(backend: FakeBackend) -> None:
    at = view("item_detail", id="a")
    next(c for c in at.checkbox if c.label == MATCH_CONSENT).check().run()
    button(at, "Find possible matches").click().run()
    assert json.loads(backend.last("POST", "/items/a/matches").content) == {"cloudConsent": True}
    assert not next(c for c in no_exceptions(at).checkbox if c.label == MATCH_CONSENT).value
    button(at, "Find possible matches").click().run()
    assert json.loads(backend.last("POST", "/items/a/matches").content) == {"cloudConsent": False}


def asked(backend: FakeBackend, method: str, path: str) -> bool:
    return any(r.method == method and r.url.path.endswith(path) for r in backend.requests)


def test_the_simple_match_says_what_agrees_and_what_differs(backend: FakeBackend) -> None:
    backend.simple_matches = {
        "method": "simple_attribute_match",
        "matches": [
            {
                "itemId": "b",
                "title": "<b>Earbuds</b> in a case",
                "score": 9,
                "sameCategory": True,
                "sharedWords": ["earbud", "wireless"],
                "sameColor": False,
                "sameCampusArea": None,
                "daysAfterLoss": -2,
                "datesFit": False,
                "sharedObjects": ["cell phone"],
            }
        ],
    }
    at = view("item_detail", id="a")
    button(at, "Compare details (no AI)").click().run()
    no_exceptions(at)
    assert backend.last("GET", "/items/a/matches/simple")
    assert not asked(backend, "POST", "/items/a/matches")  # the AI is never asked as well
    assert "##### Simple attribute match (no AI)" in [m.value for m in at.markdown]
    assert "**3 matching details**" in [m.value for m in at.markdown]
    assert "&lt;b&gt;Earbuds&lt;/b&gt; in a case" in html(at)  # user text, escaped
    assert "<b>Earbuds</b>" not in html(at)
    assert set(texts(at)) >= {
        "✓ Same category\n✓ Both mention: earbud, wireless\n✓ Both photos show: cell phone",
        "✗ Different colour\n✗ Dated 2 days before the loss",
    }
    assert not [c.value for c in at.caption if c.value.startswith("Ranked by")]
    button(at, "Open this item").click().run()
    assert no_exceptions(at).query_params["id"] == "b"


def test_a_simple_match_without_differences_lists_none(backend: FakeBackend) -> None:
    backend.simple_matches = {
        "matches": [{"itemId": "b", "title": "Earbuds", "score": 4, "sameCategory": True}]
    }
    at = view("item_detail", id="a")
    button(at, "Compare details (no AI)").click().run()
    assert "✓ Same category" in texts(no_exceptions(at))
    assert "Differences:" not in [c.value for c in at.caption]


def test_no_simple_match_is_not_an_error(backend: FakeBackend) -> None:
    at = view("item_detail", id="a")
    button(at, "Compare details (no AI)").click().run()
    assert "No open post of the opposite type shares enough details" in html(no_exceptions(at))
    backend.simple_matches = error(404, "not_found")
    button(at, "Compare details (no AI)").click().run()
    assert at.error


def test_an_ai_ranking_names_where_it_ran(backend: FakeBackend) -> None:
    backend.matches = {"matches": [{"itemId": "b"}], "source": "LOCAL_SERVER", "model": "m"}
    at = view("item_detail", id="a")
    button(at, "Find possible matches").click().run()
    captions = [c.value for c in no_exceptions(at).caption]
    assert any(
        c.endswith("AI suggestions can be wrong: check every detail yourself.") for c in captions
    )


def test_matches_page_lists_open_posts_lost_first(backend: FakeBackend) -> None:
    at = no_exceptions(view("matches"))
    assert "Pick a lost or found post" in at.caption[0].value
    options = at.selectbox[0].options
    assert options[0].startswith("Lost · Black earbuds")
    at.selectbox[0].select_index(0).run()
    button(at, "Find possible matches").click().run()
    assert backend.last("POST", "/items/a/matches")


def test_matches_page_without_posts_or_backend(backend: FakeBackend) -> None:
    backend.items = []
    assert "no open posts to match" in html(no_exceptions(view("matches")))
    backend.down = True
    assert view("matches").error


def test_navigation_buttons_on_pages(backend: FakeBackend) -> None:
    backend.matches = {"matches": [{"itemId": "b", "tier": "possible"}]}
    at = view("item_detail", id="a")
    button(at, "Find possible matches").click().run()
    assert not [c.value for c in at.caption if c.value.startswith("Ranked by")]
    button(at, "Open this item").click().run()
    button(no_exceptions(at), "Back to browse").click().run()
    at = view("item_detail")
    button(at, "Browse items").click().run()
    at = view("browse")
    button(at, "View details").click().run()
    no_exceptions(at)


def test_the_default_client_talks_to_the_configured_api() -> None:
    from findback_frontend.config import FrontendConfig

    client = session._default_factory(FrontendConfig("http://localhost:8000"), "tok")
    with client:
        assert client.signed_in


# --- report ------------------------------------------------------------------------------


REPORT_FIELDS = {"Title": "Red umbrella", "Colour": "Red", "Location": "Library entrance"}


def fill(at: AppTest, **overrides: str) -> AppTest:
    values = REPORT_FIELDS | overrides
    for field in at.text_input:
        field.set_value(values.get(field.label, ""))
    at.selectbox(key="report-category").set_value("accessories")
    at.text_area[0].set_value(overrides.get("Description", "Red folding umbrella."))
    at.text_area[1].set_value("Initials M.K. on the handle")
    return at


def publish(at: AppTest) -> AppTest:
    button(at, "Publish report").click()
    return at.run()


@pytest.mark.usefixtures("backend")
def test_report_needs_sign_in() -> None:
    at = no_exceptions(view("report"))
    links = auth_links(at)
    assert any("/api/v1/auth/login" in link for link in links)
    assert not [b for b in at.button if b.label == "Publish report"]


@pytest.mark.usefixtures("signed_in")
def test_report_shows_session_errors_other_than_sign_in(
    backend: FakeBackend,
) -> None:
    backend.fail["GET /me"] = error(503, "temporarily_unavailable")
    at = view("report")
    assert [e.value for e in at.error] == [
        "A service is temporarily unavailable. Please try again."
    ]


@pytest.mark.usefixtures("signed_in")
def test_report_with_an_expired_session_offers_sign_in(
    backend: FakeBackend,
) -> None:
    backend.user = None
    at = no_exceptions(view("report"))
    assert auth_links(at)


@pytest.mark.usefixtures("signed_in")
def test_an_invalid_report_is_explained_and_not_sent(
    backend: FakeBackend,
) -> None:
    at = publish(fill(view("report"), Title="ab"))
    assert [e.value for e in no_exceptions(at).error] == ["Title: use 3 to 120 characters."]
    assert not [r for r in backend.requests if r.method == "POST"]


@pytest.mark.usefixtures("signed_in")
def test_a_valid_report_is_published_once(
    backend: FakeBackend,
) -> None:
    at = app()
    button(at, "Report a found item").click().run()
    assert "Signed in as Prof Demo" in [c.value for c in at.caption]
    at = publish(fill(at))
    assert published(no_exceptions(at))
    sent = backend.last("POST", "/items")
    body = sent.read().decode()
    assert '"type":"found"' in body.replace(" ", "")
    assert '"expectedDetails":"Initials M.K. on the handle"' in body.replace(": ", ":")
    assert len(sent.headers["idempotency-key"]) == 36
    button(at, "View my report").click().run()
    assert "Red umbrella" in html(no_exceptions(at))


@pytest.mark.usefixtures("signed_in")
def test_a_retry_after_a_failure_reuses_the_idempotency_key(
    backend: FakeBackend,
) -> None:
    backend.fail["POST /items"] = error(503, "temporarily_unavailable")
    at = publish(fill(view("report")))
    assert at.error
    first = backend.last("POST", "/items").headers["idempotency-key"]
    at = publish(fill(at))
    assert backend.last("POST", "/items").headers["idempotency-key"] == first


class Upload:
    def __init__(self, data: bytes, name: str = "photo.jpg", kind: str | None = "image/jpeg"):
        self.data, self.name, self.type = data, name, kind

    def getvalue(self) -> bytes:
        return self.data


JPEG = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xdb\x00C\x00"
    + bytes(range(64))
    + b"\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00\xff\xc4\x00\x14\x00\x01"
    + bytes(16)
    + b"\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xd2\xcf \xff\xd9"
)


@pytest.fixture
def uploaded(monkeypatch: pytest.MonkeyPatch) -> Callable[[Upload | None], None]:
    """AppTest cannot drive a file uploader, so the uploader is replaced."""
    holder: dict[str, Upload | None] = {"file": None}
    monkeypatch.setattr(st, "file_uploader", lambda *_args, **_kwargs: holder["file"])

    def choose(upload: Upload | None) -> None:
        holder["file"] = upload

    return choose


@pytest.mark.usefixtures("signed_in")
def test_a_photo_is_checked_reviewed_blurred_and_published(
    backend: FakeBackend, uploaded: Callable[[Upload | None], None]
) -> None:
    backend.regions = [{"x": 1, "y": 1, "width": 5, "height": 5}]
    uploaded(Upload(JPEG))
    at = view("report")
    button(at, "Check this photo").click().run()
    warnings = [w.value for w in no_exceptions(at).warning]
    assert warnings[0].startswith("The automatic privacy check is unavailable")
    assert button(at, "Approve photo").disabled
    at.checkbox[0].check().run()
    button(at, "Approve photo").click().run()
    assert "Photo approved" in " ".join(s.value for s in no_exceptions(at).success)
    at = publish(fill(at))
    body = backend.last("POST", "/items").read().decode()
    assert THUMB in body
    assert "ok-1" in body
    assert published(no_exceptions(at))


@pytest.mark.usefixtures("signed_in")
def test_an_id_or_card_photo_is_blocked(
    backend: FakeBackend, uploaded: Callable[[Upload | None], None]
) -> None:
    backend.photo_result = "id_or_card"
    uploaded(Upload(JPEG))
    at = view("report")
    button(at, "Check this photo").click().run()
    assert [e.value for e in no_exceptions(at).error] == [
        "This looks like an ID document or a bank card. It cannot be published."
    ]
    assert not [b for b in at.button if b.label == "Approve photo"]


@pytest.mark.usefixtures("signed_in")
def test_a_sensitive_photo_gets_the_server_advice(
    backend: FakeBackend, uploaded: Callable[[Upload | None], None]
) -> None:
    backend.photo_result = "sensitive"
    uploaded(Upload(JPEG))
    at = view("report")
    button(at, "Check this photo").click().run()
    assert no_exceptions(at).warning[0].value.startswith("This photo may show something private")


@pytest.mark.usefixtures("signed_in")
def test_an_ok_photo_still_needs_the_review(
    backend: FakeBackend, uploaded: Callable[[Upload | None], None]
) -> None:
    backend.photo_result = "ok"
    uploaded(Upload(JPEG))
    at = view("report")
    button(at, "Check this photo").click().run()
    assert not no_exceptions(at).warning
    assert button(at, "Approve photo").disabled


@pytest.mark.parametrize("route", ["POST /photos/check", "POST /photos/redact"])
@pytest.mark.usefixtures("signed_in")
def test_photo_errors_are_shown(
    route: str,
    backend: FakeBackend,
    uploaded: Callable[[Upload | None], None],
) -> None:
    backend.fail[route] = error(400, "invalid_image")
    uploaded(Upload(JPEG))
    at = view("report")
    button(at, "Check this photo").click().run()
    if route.endswith("redact"):
        at.checkbox[0].check().run()
        button(at, "Approve photo").click().run()
    assert "This file is not a supported image (JPEG or PNG)." in [e.value for e in at.error]


@pytest.mark.usefixtures("signed_in")
def test_a_photo_over_the_size_limit_is_refused_locally(
    backend: FakeBackend, uploaded: Callable[[Upload | None], None]
) -> None:
    uploaded(Upload(b"x" * (10 * 1024 * 1024 + 1)))
    at = view("report")
    assert [e.value for e in at.error] == ["This photo is larger than 10 MB."]
    assert not [r for r in backend.requests if r.url.path.endswith("/photos/check")]


@pytest.mark.usefixtures("backend", "signed_in")
def test_removing_the_photo_forgets_the_check(uploaded: Callable[[Upload | None], None]) -> None:
    uploaded(Upload(JPEG))
    at = view("report")
    button(at, "Check this photo").click().run()
    uploaded(None)
    at.run()
    assert "report-photo-check" not in at.session_state


@pytest.mark.usefixtures("signed_in")
def test_the_backend_has_the_last_word_on_a_report(
    backend: FakeBackend,
) -> None:
    backend.fail["POST /items"] = httpx.Response(
        422, json={"code": "thumbnail_not_approved", "message": "x"}
    )
    at = publish(fill(view("report")))
    assert [e.value for e in at.error] == ["The photo must be reviewed and approved again."]
