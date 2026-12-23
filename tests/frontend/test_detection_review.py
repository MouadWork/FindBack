"""Object detection in the Streamlit pages (architecture section 8.6, V4).

The report step shows what the server detected in the object picker, which runs in the
browser and is replaced here by what it would send. The chosen object's category is offered
by a button and never applied by itself; the item page shows "Detected in photo". The page
never sends a detection to the server.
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
)
from findback_frontend.ui import photo_tools
from findback_frontend.ui.photo_tools import DRAWN, NOT_LISTED, Choice
from findback_frontend.views.report import CATEGORY_KEY
from tests.frontend.fake_backend import THUMB, FakeBackend, item, published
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


class Picker:
    """The browser's object picker: records what it is given and sends ``choice``."""

    def __init__(self) -> None:
        self.choice: dict[str, Any] | None = None
        self.shown: dict[str, Any] = {}

    def __call__(self, **arguments: Any) -> dict[str, Any]:
        self.shown = arguments["data"]
        return {"choice": self.choice}


@pytest.fixture(autouse=True)
def picker(monkeypatch: pytest.MonkeyPatch) -> Picker:
    fake = Picker()
    monkeypatch.setattr(photo_tools, "_picker", fake)
    return fake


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


def fill_and_publish(at: AppTest, backend: FakeBackend) -> tuple[AppTest, dict[str, Any]]:
    """Fill the required fields and publish (form values apply on submit)."""
    values = {"Title": "Black backpack", "Colour": "Black", "Location": "Library"}
    for field in at.text_input:
        if field.label in values:
            field.set_value(values[field.label])
    next(a for a in at.text_area if a.label == "Description").set_value("A black backpack.")
    at = press(at, "Publish report")
    assert not at.error, [e.value for e in at.error]
    assert published(at)
    body: dict[str, Any] = json.loads(backend.last("POST", "/items").content)
    return at, body


# --- report step -----------------------------------------------------------------------


@pytest.mark.usefixtures("uploaded")
def test_the_picker_gets_every_object_and_nothing_is_chosen(
    backend: FakeBackend, picker: Picker
) -> None:
    backend.detection = DETECTION
    at = checked()
    assert [(o["label"], o["pct"]) for o in picker.shown["objects"]] == [
        ("backpack", 81),
        ("cell phone", 55),
    ]
    assert picker.shown["objects"][0] | {"label": "", "pct": 0} == {
        "label": "", "pct": 0, "x": 0.1, "y": 0.2, "w": 0.5, "h": 0.6,
    }  # fmt: skip
    assert picker.shown["selected"] is None
    assert "Choose the object you lost or found." in [i.value for i in at.info]
    assert DETECTION_CAPTION in [c.value for c in at.caption]


@pytest.mark.usefixtures("uploaded")
def test_a_single_object_needs_no_question(backend: FakeBackend, picker: Picker) -> None:
    backend.detection = DETECTION | {"objects": DETECTION["objects"][1:]}
    at = checked()
    assert picker.shown["selected"] == 0
    assert not at.info


@pytest.mark.usefixtures("uploaded")
@pytest.mark.parametrize("detection", [None, UNAVAILABLE.model_dump(by_alias=True, mode="json")])
def test_without_a_detection_the_user_can_draw_or_use_the_whole_photo(
    backend: FakeBackend, picker: Picker, detection: dict[str, Any] | None
) -> None:
    backend.detection = detection
    at = approved()
    assert picker.shown["objects"] == []
    assert picker.shown["selected"] == NOT_LISTED
    assert not [b for b in at.button if b.label.startswith("Use detected category")]


@pytest.mark.usefixtures("uploaded")
def test_the_detected_category_is_only_applied_when_chosen(
    backend: FakeBackend, picker: Picker
) -> None:
    backend.detection = DETECTION
    picker.choice = {"selected": 0, "box": None}
    at = approved()
    assert at.selectbox(key=CATEGORY_KEY).value is None  # not applied by itself
    at = press(at, USE_BAGS)
    assert at.selectbox(key=CATEGORY_KEY).value == "bags"
    assert not [b for b in at.button if b.label == USE_BAGS]  # already chosen
    at, body = fill_and_publish(at, backend)
    assert body["category"] == "bags"
    assert "detection" not in body  # the server detects again; the page never sends one
    at = press(at, "Report another item")
    assert at.selectbox(key=CATEGORY_KEY).value is None  # the next report starts empty


@pytest.mark.usefixtures("uploaded")
@pytest.mark.parametrize(
    ("choice", "focus"),
    [
        (
            {"selected": 1, "box": None},
            {"label": "cell phone", "box": {"x": 0.6, "y": 0.2, "width": 0.2, "height": 0.6}},
        ),
        (
            {"selected": DRAWN, "box": {"x": 0.25, "y": 0.5, "w": 0.25, "h": 0.25}},
            {"box": {"x": 0.25, "y": 0.5, "width": 0.25, "height": 0.25}},
        ),
        ({"selected": NOT_LISTED, "box": None}, None),
    ],
)
def test_only_the_chosen_object_is_described(
    backend: FakeBackend, picker: Picker, choice: dict[str, Any], focus: dict[str, Any] | None
) -> None:
    backend.detection = DETECTION
    picker.choice = choice
    press(approved(), "Suggest details from the photo")
    sent = json.loads(backend.last("POST", "/photos/describe").content)
    assert sent.get("focus") == focus


@pytest.mark.usefixtures("uploaded")
def test_describe_waits_for_the_choice(backend: FakeBackend) -> None:
    backend.detection = DETECTION
    at = approved()
    assert next(b for b in at.button if b.label == "Suggest details from the photo").disabled


@pytest.mark.parametrize(
    "value",
    [
        None,
        "0",
        {"selected": True},
        {"selected": 2},
        {"selected": -3},
        {"selected": DRAWN, "box": None},
        {"selected": DRAWN, "box": {"x": 0.1, "y": 0.1, "w": 0.001, "h": 0.5}},
        {"selected": DRAWN, "box": {"x": "a", "y": 0.1, "w": 0.5, "h": 0.5}},
    ],
)
def test_an_unusable_choice_from_the_browser_is_ignored(value: object) -> None:
    assert photo_tools.parsed_choice(value, 2) is None


def test_a_drawn_box_is_clipped_to_the_photo() -> None:
    choice = photo_tools.parsed_choice(
        {"selected": DRAWN, "box": {"x": 0.5, "y": -1, "w": 0.9, "h": 0.5}}, 0
    )
    assert isinstance(choice, Choice)
    assert choice.box is not None
    assert (choice.box.x, choice.box.y, choice.box.width) == (0.5, 0.0, 0.5)


@pytest.mark.usefixtures("uploaded")
def test_ignoring_the_suggestion_keeps_the_users_category(
    backend: FakeBackend, picker: Picker
) -> None:
    backend.detection = DETECTION
    picker.choice = {"selected": 0, "box": None}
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


def test_many_outlines_start_hidden(backend: FakeBackend) -> None:
    many = DETECTION | {"objects": [DETECTION["objects"][1]] * 4}
    backend.items[0] |= {"detection": many, "thumbnailDataUrl": THUMB}
    at = page("item_detail", id="a")
    assert 'class="fb-box"' not in "".join(h.proto.body for h in at.get("html"))
    at.toggle[0].set_value(True)
    ok(at.run())
    assert "".join(h.proto.body for h in at.get("html")).count('class="fb-box"') == 4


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
