"""The report page's photo review (R4, R5).

R5: the user draws, moves and removes blur areas on the photo itself. The editor runs in
the browser (``ui.photo_tools``) and sends back coordinates; here it is replaced by what it
would send. No preview image is ever kept.

R4: an approved thumbnail can be described by ``/photos/describe``. Suggestions fill
only empty fields; nothing the user wrote is replaced.
"""

import base64
import json
from collections.abc import Callable
from typing import Any

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import findback_frontend.session as session
from findback_contracts.ai import DescribePhotoResponse
from findback_contracts.enums import InferenceSource, ItemCategory
from findback_contracts.limits import COLOR_MAX, PHOTO_REGIONS_MAX, TITLE_MAX
from findback_contracts.photos import Region
from findback_frontend.presentation import DescribedFields, described_caption, fill_empty_fields
from findback_frontend.ui import photo_tools
from findback_frontend.views import report as report_view
from findback_frontend.views.report import (
    COLOR_KEY,
    DESCRIBE,
    DESCRIBE_NO_ANSWER,
    DESCRIBE_UNAVAILABLE,
    DESCRIBED_STATE,
    DESCRIPTION_KEY,
    TITLE_KEY,
    TOO_MANY_REGIONS,
)
from tests.frontend.fake_backend import THUMB, FakeBackend, error, published
from tests.frontend.test_pages import JPEG, Upload

TIMEOUT = 30
APPROVE = "Approve photo"
SUGGESTED = {"x": 1, "y": 1, "width": 5, "height": 5}


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    fake = FakeBackend()
    monkeypatch.setattr(session, "client_factory", fake.factory)
    monkeypatch.setattr(session, "session_token", lambda: "session-1")
    return fake


@pytest.fixture
def uploaded(monkeypatch: pytest.MonkeyPatch) -> Callable[[Upload | None], None]:
    """AppTest cannot drive a file uploader, so the uploader is replaced."""
    holder: dict[str, Upload | None] = {"file": Upload(JPEG)}
    monkeypatch.setattr(st, "file_uploader", lambda *_args, **_kwargs: holder["file"])

    def choose(upload: Upload | None) -> None:
        holder["file"] = upload

    return choose


def report() -> AppTest:
    def script() -> None:
        from findback_frontend.views import report

        report.render()

    return AppTest.from_function(script, default_timeout=TIMEOUT).run()


def ok(at: AppTest) -> AppTest:
    assert not at.exception, [e.value for e in at.exception]
    return at


def press(at: AppTest, label: str) -> AppTest:
    next(b for b in at.button if b.label == label).click()
    return ok(at.run())


def checked(backend: FakeBackend) -> AppTest:
    """The report page with a photo uploaded and checked by the server."""
    del backend  # the fixture must be active
    return press(report(), "Check this photo")


def approve(at: AppTest) -> AppTest:
    next(c for c in at.checkbox if c.label.startswith("I reviewed")).check()
    ok(at.run())
    return press(at, APPROVE)


def sent_regions(backend: FakeBackend) -> list[dict[str, int]]:
    content = backend.last("POST", "/photos/redact").content.decode("latin-1")
    field = content.split('name="regions"\r\n\r\n', 1)[1].split("\r\n", 1)[0]
    regions: list[dict[str, int]] = json.loads(field)
    return regions


# --- R5: blur areas from the editor -----------------------------------------------------------


type Areas = list[dict[str, Any]]


@pytest.fixture
def editor(monkeypatch: pytest.MonkeyPatch) -> Callable[[Areas | None], None]:
    """Sets what the browser's editor sends; None: the user has not touched it."""
    sent: dict[str, Areas | None] = {"areas": None}

    def fake(**arguments: Any) -> dict[str, Any]:
        areas = sent["areas"]
        return {"regions": arguments["data"]["regions"] if areas is None else areas}

    monkeypatch.setattr(photo_tools, "_editor", fake)

    def send(areas: Areas | None) -> None:
        sent["areas"] = areas

    return send


def area(
    x: int, y: int, w: int, h: int, *, kind: str = "manual", on: bool = True
) -> dict[str, Any]:
    return {"x": x, "y": y, "w": w, "h": h, "kind": kind, "on": on}


@pytest.mark.usefixtures("uploaded")
def test_drawn_areas_are_blurred(
    backend: FakeBackend, editor: Callable[[Areas | None], None]
) -> None:
    editor([area(64, 48, 320, 96), area(0, 0, 10, 10)])
    approve(checked(backend))
    assert sent_regions(backend) == [
        {"x": 64, "y": 48, "width": 320, "height": 96},
        {"x": 0, "y": 0, "width": 10, "height": 10},
    ]


@pytest.mark.usefixtures("uploaded", "editor")
def test_a_suggestion_is_not_blurred_until_the_user_accepts_it(backend: FakeBackend) -> None:
    backend.regions = [SUGGESTED]
    at = checked(backend)
    assert any("not blurred: 1" in w.value for w in at.warning)
    approve(at)
    assert sent_regions(backend) == []


@pytest.mark.usefixtures("uploaded")
def test_an_accepted_suggestion_is_blurred(
    backend: FakeBackend, editor: Callable[[Areas | None], None]
) -> None:
    backend.regions = [SUGGESTED]
    editor([area(1, 1, 5, 5, kind="suggested")])
    at = checked(backend)
    assert not any("not blurred" in w.value for w in at.warning)
    approve(at)
    assert sent_regions(backend) == [SUGGESTED]


@pytest.mark.usefixtures("uploaded")
def test_more_than_the_maximum_of_areas_is_refused_on_approval(
    backend: FakeBackend, editor: Callable[[Areas | None], None]
) -> None:
    editor([area(n, 0, 5, 5) for n in range(PHOTO_REGIONS_MAX + 1)])
    at = approve(checked(backend))
    assert [e.value for e in at.error] == [TOO_MANY_REGIONS]
    assert not [r for r in backend.requests if r.url.path.endswith("/photos/redact")]
    editor([area(n, 0, 5, 5) for n in range(PHOTO_REGIONS_MAX)])
    press(at, APPROVE)
    assert len(sent_regions(backend)) == PHOTO_REGIONS_MAX


@pytest.mark.usefixtures("uploaded")
def test_no_photo_is_ever_kept_in_the_session(
    backend: FakeBackend, editor: Callable[[Areas | None], None]
) -> None:
    editor([area(0, 0, 10, 10)])
    at = approve(checked(backend))
    photo_text = base64.b64encode(JPEG).decode("ascii")
    for key, value in at.session_state.to_dict().items():
        assert not isinstance(value, bytes | bytearray), key
        assert photo_text not in repr(value), key


def test_areas_belong_to_one_photo(
    backend: FakeBackend,
    uploaded: Callable[[Upload | None], None],
    editor: Callable[[Areas | None], None],
) -> None:
    editor([area(0, 0, 10, 10)])
    checked(backend)
    editor(None)
    uploaded(Upload(JPEG + b"\x00"))  # another photo starts without areas
    approve(checked(backend))
    assert sent_regions(backend) == []


def test_areas_from_the_browser_are_clipped_and_bad_ones_skipped() -> None:
    found = photo_tools.chosen_regions(
        [
            area(-5, -5, 20, 20),
            area(630, 470, 100, 100),
            {"on": True},
            "x",
            area(1, 1, 5, 5, on=False),
        ],
        640,
        480,
    )
    assert found == [
        Region(x=0, y=0, width=20, height=20),
        Region(x=630, y=470, width=10, height=10),
    ]


# --- R4: describe the approved photo ---------------------------------------------------------


def suggestion(**fields: Any) -> DescribePhotoResponse:
    base: dict[str, Any] = {
        "title": "Blue water bottle",
        "category": "accessories",
        "color": "Blue",
        "description": "A blue metal bottle with a dent.",
        "source": "LOCAL_SERVER",
    }
    return DescribePhotoResponse.model_validate(base | fields)


def test_only_empty_fields_are_filled() -> None:
    merged = fill_empty_fields(
        {"title": "My bottle", "color": "  ", "description": ""}, suggestion()
    )
    assert merged == DescribedFields(
        filled={"color": "Blue", "description": "A blue metal bottle with a dent."},
        kept=["Title"],
    )


def test_empty_suggestions_fill_nothing() -> None:
    merged = fill_empty_fields({}, suggestion(title="", color="", description=""))
    assert merged == DescribedFields(filled={}, kept=[])


def test_suggestions_are_cut_to_the_field_limits() -> None:
    merged = fill_empty_fields({}, suggestion(title="t" * 500, color="c" * 500))
    assert len(merged.filled["title"]) == TITLE_MAX
    assert len(merged.filled["color"]) == COLOR_MAX


def test_the_caption_uses_fixed_wording_and_labels() -> None:
    result = suggestion(source=InferenceSource.CLOUD_GEMINI, category=ItemCategory.BAGS)
    caption = described_caption(result, DescribedFields(filled={"color": "Blue"}, kept=["Title"]))
    assert "Processed in the cloud by Google Gemini" in caption
    assert "Filled in: Colour." in caption
    assert "Kept as you wrote them: Title." in caption
    assert "Suggested category: " in caption
    assert "Blue water bottle" not in caption
    assert "described a person" not in caption


def test_the_caption_says_which_fields_were_left_out_for_naming_a_person() -> None:
    """Phase 13 live run: the vision model titled a found backpack "Hiker with backpack"."""
    result = suggestion(title="", withheld_fields=["title"])
    merged = fill_empty_fields({}, result)
    assert "title" not in merged.filled  # nothing to fill: the server dropped it
    caption = described_caption(result, merged)
    assert "Left empty because the suggestion described a person: Title." in caption
    assert "Please describe the object yourself." in caption


def test_the_client_sends_only_the_approved_thumbnail(backend: FakeBackend) -> None:
    with backend.client("session-1") as api:
        result = api.describe_photo(THUMB, "ok-1")
    assert result.title == "Blue water bottle"
    body = json.loads(backend.last("POST", "/photos/describe").content)
    assert body == {"thumbnailDataUrl": THUMB, "approvalToken": "ok-1", "cloudConsent": False}


@pytest.mark.usefixtures("backend")
def test_no_describe_button_without_an_approved_photo(
    uploaded: Callable[[Upload | None], None],
) -> None:
    uploaded(None)
    at = ok(report())
    assert not [b for b in at.button if b.label == DESCRIBE]


@pytest.mark.usefixtures("uploaded")
def test_describe_fills_empty_fields_and_keeps_typed_ones(backend: FakeBackend) -> None:
    at = approve(checked(backend))
    at.text_input(key=TITLE_KEY).set_value("My own title")
    at = press(at, DESCRIBE)
    assert at.text_input(key=TITLE_KEY).value == "My own title"
    assert at.text_input(key=COLOR_KEY).value == "Blue"
    assert at.text_area(key=DESCRIPTION_KEY).value == "A blue metal bottle with a dent."
    captions = " ".join(c.value for c in at.caption)
    assert "Kept as you wrote them: Title." in captions
    assert "Filled in: Colour, Description." in captions
    original = base64.b64encode(JPEG).decode("ascii")
    assert original not in backend.last("POST", "/photos/describe").content.decode()


@pytest.mark.usefixtures("uploaded")
def test_a_second_describe_never_replaces_what_the_user_typed(backend: FakeBackend) -> None:
    """The untouched first suggestion gives way to the new one; the edited colour stays."""
    at = press(approve(checked(backend)), DESCRIBE)
    at.text_input(key=COLOR_KEY).set_value("Navy")
    backend.described = {"title": "Other", "color": "Green", "description": "Other text."}
    at = press(at, DESCRIBE)
    assert at.text_input(key=TITLE_KEY).value == "Other"
    assert at.text_input(key=COLOR_KEY).value == "Navy"


@pytest.mark.usefixtures("uploaded")
def test_without_ai_the_user_fills_the_fields(backend: FakeBackend) -> None:
    backend.fail["POST /photos/describe"] = error(503, "temporarily_unavailable")
    at = press(approve(checked(backend)), DESCRIBE)
    assert [i.value for i in at.info] == [DESCRIBE_UNAVAILABLE]
    assert at.text_input(key=TITLE_KEY).value == ""
    # Next to the button, inside the form (it was below "Publish report"), and only once.
    (form,) = at.get("form")
    assert [i.value for i in form.info] == [DESCRIBE_UNAVAILABLE]
    assert not at.run().info


@pytest.mark.usefixtures("uploaded")
def test_a_cloud_ai_that_does_not_answer_is_not_called_missing(backend: FakeBackend) -> None:
    """Regression (2026-12-23): Gemini was on, and the page said that no AI was available."""
    backend.ai = {
        "serverTextAi": False,
        "serverPhotoAi": False,
        "cloudAi": True,
        "cloudLimitReached": False,
        "detection": True,
    }
    backend.fail["POST /photos/describe"] = error(503, "temporarily_unavailable")
    at = press(approve(checked(backend)), DESCRIBE)
    (form,) = at.get("form")
    assert [i.value for i in form.info] == [DESCRIBE_NO_ANSWER]


@pytest.mark.usefixtures("uploaded")
def test_a_refused_thumbnail_is_explained(backend: FakeBackend) -> None:
    backend.fail["POST /photos/describe"] = error(422, "thumbnail_not_approved")
    at = press(approve(checked(backend)), DESCRIBE)
    assert [e.value for e in at.error] == ["The photo must be reviewed and approved again."]
    (form,) = at.get("form")
    assert [e.value for e in form.error] == ["The photo must be reviewed and approved again."]


@pytest.mark.usefixtures("uploaded")
def test_described_details_are_published(backend: FakeBackend) -> None:
    at = press(approve(checked(backend)), DESCRIBE)
    for field in at.text_input:
        if field.label == "Location":
            field.set_value("Library entrance")
    at = press(at, "Publish report")
    body = json.loads(backend.last("POST", "/items").content)
    assert (body["title"], body["color"]) == ("Blue water bottle", "Blue")
    assert body["thumbnailDataUrl"] == THUMB
    assert published(at)
    assert DESCRIBED_STATE not in at.session_state
    assert not [c for c in at.caption if c.value.startswith("Suggested from the approved photo")]


@pytest.mark.usefixtures("uploaded")
def test_a_clear_check_with_marked_areas_never_says_nothing_private(backend: FakeBackend) -> None:
    """Regression (2026-12-18): the local vision model passed photos of people while the
    detector marked them, and the page said "found nothing private" above the areas."""
    backend.photo_result = "ok"
    backend.regions = [{"x": 10, "y": 10, "width": 50, "height": 80}]
    at = checked(backend)
    assert report_view.CHECK_OK_BUT_MARKED in [w.value for w in at.warning]
    assert report_view.CHECK_OK not in page_html(at)
    backend.regions = []
    at = checked(backend)
    assert report_view.CHECK_OK in page_html(at)
    assert not at.warning


def page_html(at: AppTest) -> str:
    return " ".join(str(element.proto) for element in at.get("html"))


def consent_box(at: AppTest) -> Any:
    return next(c for c in at.checkbox if c.label == report_view.DESCRIBE_CONSENT)


@pytest.mark.parametrize("failing", [False, True])
@pytest.mark.usefixtures("uploaded")
def test_cloud_consent_covers_one_suggestion_only(backend: FakeBackend, failing: bool) -> None:
    """Q7, option b: the thumbnail may reach the cloud only for the one ticked request."""
    if failing:
        backend.fail["POST /photos/describe"] = error(503, "temporarily_unavailable")
    at = approve(checked(backend))
    press(at, DESCRIBE)
    assert json.loads(backend.last("POST", "/photos/describe").content)["cloudConsent"] is False
    consent_box(at).check()
    at = press(at, DESCRIBE)
    assert json.loads(backend.last("POST", "/photos/describe").content)["cloudConsent"] is True
    assert consent_box(at).value is False  # withdrawn, whatever the answer
    at = press(at, DESCRIBE)
    assert json.loads(backend.last("POST", "/photos/describe").content)["cloudConsent"] is False
