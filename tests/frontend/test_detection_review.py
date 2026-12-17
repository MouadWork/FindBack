"""Object detection in the Streamlit pages (architecture section 8.6, V4).

The report step lists what the server detected and outlines it in the preview; the
detected category is offered by a button and never applied by itself; the item page
shows "Detected in photo". The page never sends a detection to the server.
"""

import json
from collections.abc import Callable
from typing import Any

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_contracts.detections import UNAVAILABLE, DetectionResult
from findback_frontend.presentation import (
    DETECTED_ITEM_CAPTION,
    DETECTION_CAPTION,
    detection_lines,
    detection_outlines,
)
from findback_frontend.views.report import CATEGORY_KEY
from tests.frontend.fake_backend import THUMB, FakeBackend, item
from tests.frontend.test_pages import JPEG, Upload

TIMEOUT = 30
USE_BAGS = "Use detected category: 🎒 Bags"


def _object(label: str, confidence: float, hint: str | None, **box: float) -> dict[str, Any]:
    where = {"x": 0.1, "y": 0.2, "width": 0.5, "height": 0.6} | box
    return {"label": label, "categoryHint": hint, "confidence": confidence, "box": where}


DETECTION: dict[str, Any] = {
    "status": "ok",
    "model": "yolox_tiny",
    "modelSha256": "0123456789ab",
    "latencyMs": 42,
    "objects": [
        _object("cell phone", 0.55, "electronics", x=0.6, width=0.2),
        _object("backpack", 0.81, "bags"),
    ],
    "suggestedCategory": "bags",
}


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    fake = FakeBackend(items=[item("a", title="Black backpack")])
    monkeypatch.setattr(session, "client_factory", fake.factory)
    monkeypatch.setattr(session, "session_token", lambda: "session-1")
    return fake


@pytest.fixture
def uploaded(monkeypatch: pytest.MonkeyPatch) -> Callable[[Upload | None], None]:
    holder: dict[str, Upload | None] = {"file": Upload(JPEG)}
    monkeypatch.setattr(st, "file_uploader", lambda *_args, **_kwargs: holder["file"])

    def choose(upload: Upload | None) -> None:
        holder["file"] = upload

    return choose


def ok(at: AppTest) -> AppTest:
    assert not at.exception, [e.value for e in at.exception]
    return at


def press(at: AppTest, label: str) -> AppTest:
    next(b for b in at.button if b.label == label).click()
    return ok(at.run())


def page(name: str, **query: str) -> AppTest:
    def script(module: str) -> None:
        import importlib

        importlib.import_module(module).render()

    at = AppTest.from_function(
        script, args=(f"findback_frontend.views.{name}",), default_timeout=TIMEOUT
    )
    for key, value in query.items():
        at.query_params[key] = value
    return ok(at.run())


def checked() -> AppTest:
    return press(page("report"), "Check this photo")


def approved() -> AppTest:
    at = checked()
    next(c for c in at.checkbox if c.label.startswith("I reviewed")).check()
    return press(ok(at.run()), "Approve photo")


def texts(at: AppTest) -> list[str]:
    return [t.value for t in at.text]


def preview(at: AppTest) -> str:
    return "".join(h.proto.body for h in at.get("html") if "fb-preview" in h.proto.body)


def fill_and_publish(at: AppTest, backend: FakeBackend) -> tuple[AppTest, dict[str, Any]]:
    """Fill the required fields and publish (form values apply on submit)."""
    values = {"Title": "Black backpack", "Colour": "Black", "Campus area": "Library"}
    for field in at.text_input:
        if field.label in values:
            field.set_value(values[field.label])
    next(a for a in at.text_area if a.label == "Description").set_value("A black backpack.")
    at = press(at, "Publish report")
    assert not at.error, [e.value for e in at.error]
    assert "Your report is published." in [s.value for s in at.success]
    body: dict[str, Any] = json.loads(backend.last("POST", "/items").content)
    return at, body


# --- report step -----------------------------------------------------------------------


@pytest.mark.usefixtures("uploaded")
def test_detected_objects_are_listed_and_outlined(backend: FakeBackend) -> None:
    backend.detection = DETECTION
    at = checked()
    assert "Detected in this photo" in "".join(h.proto.body for h in at.get("html"))
    assert texts(at)[:2] == ["• backpack (81%)", "• cell phone (55%)"]
    assert DETECTION_CAPTION in [c.value for c in at.caption]
    shown = preview(at)
    assert shown.count("fb-detected") == 2
    assert shown.count("fb-blur-area") == 0  # outlined, never blurred or chosen for you
    assert "left:10.000%;top:20.000%;width:50.000%;height:60.000%" in shown


@pytest.mark.usefixtures("uploaded")
@pytest.mark.parametrize("detection", [None, UNAVAILABLE.model_dump(by_alias=True, mode="json")])
def test_nothing_is_shown_without_a_detection(
    backend: FakeBackend, detection: dict[str, Any] | None
) -> None:
    backend.detection = detection
    at = approved()
    assert "Detected in this photo" not in "".join(h.proto.body for h in at.get("html"))
    assert "fb-detected" not in preview(checked())
    assert not [b for b in at.button if b.label.startswith("Use detected category")]


@pytest.mark.usefixtures("uploaded")
def test_the_detected_category_is_only_applied_when_chosen(backend: FakeBackend) -> None:
    backend.detection = DETECTION
    at = approved()
    assert at.selectbox(key=CATEGORY_KEY).value != "bags"  # not applied by itself
    at = press(at, USE_BAGS)
    assert at.selectbox(key=CATEGORY_KEY).value == "bags"
    assert not [b for b in at.button if b.label == USE_BAGS]  # already chosen
    at, body = fill_and_publish(at, backend)
    assert body["category"] == "bags"
    assert "detection" not in body  # the server detects again; the page never sends one
    # The next report starts from the default category again, not the detected one.
    assert at.selectbox(key=CATEGORY_KEY).value == "electronics"


@pytest.mark.usefixtures("uploaded")
def test_ignoring_the_suggestion_keeps_the_users_category(backend: FakeBackend) -> None:
    backend.detection = DETECTION
    at = approved()
    at.selectbox(key=CATEGORY_KEY).set_value("keys")
    _, body = fill_and_publish(at, backend)
    assert body["category"] == "keys"


@pytest.mark.usefixtures("uploaded")
def test_no_category_button_before_the_photo_is_approved(backend: FakeBackend) -> None:
    backend.detection = DETECTION
    at = checked()
    assert not [b for b in at.button if b.label == USE_BAGS]


# --- item details ----------------------------------------------------------------------


def test_item_details_show_what_was_detected(backend: FakeBackend) -> None:
    backend.items[0]["detection"] = DETECTION
    at = page("item_detail", id="a")
    body = "".join(h.proto.body for h in at.get("html"))
    assert "Detected in photo" in body
    assert DETECTED_ITEM_CAPTION in body
    # Chips, most confident first, with the detector's own score.
    chips = body.split('class="fb-chips"', 1)[1]
    assert chips.index("backpack") < chips.index("cell phone")
    assert "<small>81%</small>" in chips
    assert "<small>55%</small>" in chips


def test_the_item_photo_outlines_detected_objects(backend: FakeBackend) -> None:
    backend.items[0] |= {"detection": DETECTION, "thumbnailDataUrl": THUMB}
    at = page("item_detail", id="a")
    body = "".join(h.proto.body for h in at.get("html"))
    assert body.count('class="fb-box"') == 2
    assert "left:10.000%;top:20.000%;width:50.000%;height:60.000%" in body
    assert "<span>backpack 81%</span>" in body
    assert "hints only" in body


def test_a_photo_without_detection_has_no_outlines(backend: FakeBackend) -> None:
    backend.items[0]["thumbnailDataUrl"] = THUMB
    at = page("item_detail", id="a")
    body = "".join(h.proto.body for h in at.get("html"))
    assert 'class="fb-viewer"' in body
    assert 'class="fb-box"' not in body


@pytest.mark.parametrize("detection", [None, UNAVAILABLE.model_dump(by_alias=True, mode="json")])
def test_item_details_without_detection(
    backend: FakeBackend, detection: dict[str, Any] | None
) -> None:
    if detection is not None:
        backend.items[0]["detection"] = detection
    at = page("item_detail", id="a")
    assert "Detected in photo" not in "".join(h.proto.body for h in at.get("html"))


# --- presentation ----------------------------------------------------------------------


def test_detection_lines_are_sorted_and_rounded() -> None:
    result = DetectionResult.model_validate(DETECTION)
    assert detection_lines(result) == ["backpack (81%)", "cell phone (55%)"]
    assert detection_lines(None) == []
    assert detection_lines(UNAVAILABLE) == []


def test_outlines_hold_numbers_and_an_escaped_label_only() -> None:
    result = DetectionResult.model_validate(DETECTION)
    html = detection_outlines(result)
    assert html.count('class="fb-detected"') == 2
    assert 'title="backpack"' in html
    assert detection_outlines(UNAVAILABLE) == ""
    assert detection_outlines(None) == ""
