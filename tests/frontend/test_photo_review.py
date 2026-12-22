"""The report page's photo review (R4, R5).

R5: the user adds and removes their own blur areas (decision D2: number inputs and a
live preview). The preview is drawn by the browser; no preview image is ever kept.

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
from findback_frontend.presentation import (
    DescribedFields,
    described_caption,
    fill_empty_fields,
    preview_html,
    region_problem,
)
from findback_frontend.views import report as report_view
from findback_frontend.views.report import (
    ADD_REGION,
    COLOR_KEY,
    DESCRIBE,
    DESCRIBE_UNAVAILABLE,
    DESCRIBED_STATE,
    DESCRIPTION_KEY,
    REGIONS_STATE,
    REMOVE_REGION,
    TITLE_KEY,
    TOO_MANY_REGIONS,
    CustomRegions,
)
from tests.frontend.fake_backend import THUMB, FakeBackend, error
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


def number(at: AppTest, label: str) -> Any:
    return next(n for n in at.number_input if n.label == label)


def add_area(at: AppTest, x: int, y: int, width: int, height: int) -> AppTest:
    for label, value in (("Left", x), ("Top", y), ("Width", width), ("Height", height)):
        number(at, label).set_value(value)
    ok(at.run())
    return press(at, ADD_REGION)


def preview(at: AppTest) -> str:
    return "".join(h.proto.body for h in at.get("html") if "fb-preview" in h.proto.body)


def approve(at: AppTest) -> AppTest:
    next(c for c in at.checkbox if c.label.startswith("I reviewed")).check()
    ok(at.run())
    return press(at, APPROVE)


def sent_regions(backend: FakeBackend) -> list[dict[str, int]]:
    content = backend.last("POST", "/photos/redact").content.decode("latin-1")
    field = content.split('name="regions"\r\n\r\n', 1)[1].split("\r\n", 1)[0]
    regions: list[dict[str, int]] = json.loads(field)
    return regions


# --- R5: the user's own blur areas ------------------------------------------------------------


@pytest.mark.usefixtures("uploaded")
def test_an_added_area_is_previewed_listed_and_blurred(backend: FakeBackend) -> None:
    at = add_area(checked(backend), 64, 48, 320, 96)
    assert "Area 1: from (64, 48), 320 by 96" in [t.value for t in at.text]
    shown = preview(at)
    assert shown.count("fb-blur-area") == 1
    assert "left:10.000%;top:10.000%;width:50.000%;height:20.000%" in shown
    approve(at)
    assert sent_regions(backend) == [{"x": 64, "y": 48, "width": 320, "height": 96}]


@pytest.mark.usefixtures("uploaded")
def test_own_areas_are_added_to_the_suggested_ones(backend: FakeBackend) -> None:
    backend.regions = [SUGGESTED]
    at = add_area(checked(backend), 0, 0, 10, 10)
    assert preview(at).count("fb-blur-area") == 2
    approve(at)
    assert sent_regions(backend) == [SUGGESTED, {"x": 0, "y": 0, "width": 10, "height": 10}]


@pytest.mark.usefixtures("uploaded")
def test_an_area_can_be_removed_again(backend: FakeBackend) -> None:
    at = add_area(checked(backend), 0, 0, 10, 10)
    at = add_area(at, 20, 20, 30, 30)
    next(b for b in at.button if b.label == REMOVE_REGION).click()  # the first area
    at = ok(at.run())
    assert [t.value for t in at.text if t.value.startswith("Area")] == [
        "Area 1: from (20, 20), 30 by 30"
    ]
    assert preview(at).count("fb-blur-area") == 1
    approve(at)
    assert sent_regions(backend) == [{"x": 20, "y": 20, "width": 30, "height": 30}]


@pytest.mark.usefixtures("uploaded")
def test_an_area_outside_the_photo_cannot_be_added(backend: FakeBackend) -> None:
    at = checked(backend)
    for label, value in (("Left", 600), ("Width", 100)):
        number(at, label).set_value(value)
    at = ok(at.run())
    assert next(b for b in at.button if b.label == ADD_REGION).disabled
    assert "This area goes outside the photo (640 by 480)." in [c.value for c in at.caption]


@pytest.mark.usefixtures("uploaded")
def test_the_preview_starts_without_areas(backend: FakeBackend) -> None:
    shown = preview(checked(backend))
    assert shown.count("fb-blur-area") == 0
    assert 'src="data:image/jpeg;base64,' in shown


@pytest.mark.usefixtures("uploaded")
def test_no_preview_or_photo_is_ever_kept_in_the_session(backend: FakeBackend) -> None:
    at = approve(add_area(checked(backend), 0, 0, 10, 10))
    photo_text = base64.b64encode(JPEG).decode("ascii")
    state = at.session_state.to_dict()
    assert REGIONS_STATE in state
    for key, value in state.items():
        assert not isinstance(value, bytes | bytearray), key
        assert photo_text not in repr(value), key
        assert "fb-preview" not in repr(value), key


def test_removing_the_photo_forgets_its_areas(
    backend: FakeBackend, uploaded: Callable[[Upload | None], None]
) -> None:
    at = add_area(checked(backend), 0, 0, 10, 10)
    assert REGIONS_STATE in at.session_state
    uploaded(None)
    at = ok(at.run())
    assert REGIONS_STATE not in at.session_state


def test_areas_belong_to_one_photo(
    backend: FakeBackend, uploaded: Callable[[Upload | None], None]
) -> None:
    at = add_area(checked(backend), 0, 0, 10, 10)
    uploaded(Upload(JPEG + b"\x00"))  # another photo
    at = press(ok(at.run()), "Check this photo")
    assert not [t for t in at.text if t.value.startswith("Area")]
    assert preview(at).count("fb-blur-area") == 0


@pytest.mark.usefixtures("uploaded")
def test_more_than_the_maximum_of_areas_is_refused_on_approval(backend: FakeBackend) -> None:
    backend.regions = [SUGGESTED] * PHOTO_REGIONS_MAX
    at = checked(backend)
    blur = at.checkbox[0]
    blur.uncheck()
    at = add_area(ok(at.run()), 0, 0, 10, 10)  # allowed: no suggested area is chosen
    at.checkbox[0].check()  # now the maximum plus this one
    at = approve(ok(at.run()))
    assert [e.value for e in at.error] == [TOO_MANY_REGIONS]
    assert not [r for r in backend.requests if r.url.path.endswith("/photos/redact")]
    assert not [s for s in at.success if "Photo approved" in s.value]


@pytest.mark.usefixtures("uploaded")
def test_the_maximum_of_areas_is_still_accepted(backend: FakeBackend) -> None:
    backend.regions = [SUGGESTED] * PHOTO_REGIONS_MAX
    at = checked(backend)
    assert next(b for b in at.button if b.label == ADD_REGION).disabled
    approve(at)
    assert len(sent_regions(backend)) == PHOTO_REGIONS_MAX


def test_region_limits() -> None:
    inside = Region(x=0, y=0, width=640, height=480)
    assert region_problem(inside, 640, 480, 0) is None
    assert region_problem(inside, 640, 480, PHOTO_REGIONS_MAX) == (
        f"At most {PHOTO_REGIONS_MAX} blur areas."
    )
    assert region_problem(Region(x=1, y=0, width=640, height=1), 640, 480, 0) is not None
    assert region_problem(Region(x=0, y=0, width=0, height=1), 640, 480, 0) is not None


def test_the_preview_markup_holds_numbers_only() -> None:
    html = preview_html(
        b"\x89PNG", "image/png", 200, 100, [Region(x=50, y=25, width=100, height=50)]
    )
    assert 'src="data:image/png;base64,iVBORw=="' in html
    assert "left:25.000%;top:25.000%;width:50.000%;height:50.000%" in html


def test_the_preview_never_trusts_the_uploaded_type() -> None:
    html = preview_html(b"x", 'image/svg+xml" onerror="alert(1)', 10, 10, [])
    assert 'src="data:image/jpeg;base64,' in html
    assert "onerror" not in html


def test_saved_areas_are_coordinates_only() -> None:
    saved = CustomRegions("digest", (Region(x=1, y=2, width=3, height=4),))
    assert all(isinstance(region, Region) for region in saved.regions)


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
def test_a_second_describe_replaces_nothing(backend: FakeBackend) -> None:
    at = press(approve(checked(backend)), DESCRIBE)
    at.text_input(key=COLOR_KEY).set_value("Navy")
    backend.described = {"title": "Other", "color": "Green", "description": "Other text."}
    at = press(at, DESCRIBE)
    assert at.text_input(key=TITLE_KEY).value == "Blue water bottle"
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
        if field.label == "Campus area":
            field.set_value("Library entrance")
    at = press(at, "Publish report")
    body = json.loads(backend.last("POST", "/items").content)
    assert (body["title"], body["color"]) == ("Blue water bottle", "Blue")
    assert body["thumbnailDataUrl"] == THUMB
    assert "Your report is published." in [s.value for s in at.success]
    assert DESCRIBED_STATE not in at.session_state
    assert not [c for c in at.caption if c.value.startswith("Suggested from the approved photo")]
    assert REGIONS_STATE not in at.session_state


@pytest.mark.usefixtures("uploaded")
def test_a_clear_check_with_marked_areas_never_says_nothing_private(backend: FakeBackend) -> None:
    """Regression (2026-12-18): the local vision model passed photos of people while the
    detector marked them, and the page said "found nothing private" above the areas."""
    backend.photo_result = "ok"
    backend.regions = [{"x": 10, "y": 10, "width": 50, "height": 80}]
    at = checked(backend)
    assert [w.value for w in at.warning] == [report_view.CHECK_OK_BUT_MARKED]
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
