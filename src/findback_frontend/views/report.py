"""Report a lost or found item through ``POST /items``.

The optional photo follows the backend's privacy pipeline (architecture section 8.4):
``/photos/check`` first (ID or bank card photos are blocked when a check runs), then the
user reviews it and ``/photos/redact`` blurs the chosen regions and returns the only
thumbnail the backend accepts, signed by an approval token. The original photo is never
stored.

Ownership questions can be suggested by ``/ai/ownership-questions``. Only the public
title and description are sent, never the private details; the server answers with static
templates when no AI is available. Suggestions
are added to an ordinary text box, so the user edits, keeps or deletes each one.

While reviewing the photo, the user draws, moves and resizes blur areas on it and accepts
or ignores the server's suggestions (``ui.photo_tools``). The browser shows the blur while
editing; no preview image is made or kept, and the server alone blurs the published
thumbnail.

Once a photo is approved, ``/photos/describe`` can suggest a title, colour and
description from the blurred thumbnail (never the original). Suggestions only fill
empty fields: nothing the user wrote is replaced, and the category is only suggested.
How that is offered depends on what the server can do (``ui.ai_help``): the thumbnail goes
to the cloud AI only when the user presses a button that says so, or ticks a box that is
unticked again before the form is drawn next.

Local object detection (architecture section 8.6, V4): the check may list objects the
server found, numbered on the photo; the user picks theirs or draws a box around an item that
was not found, and suggestions then describe only that. The detected category is offered
by a "use" button and never applied by itself; the server detects again on the approved
thumbnail when the item is saved, and never takes a detection from this page.
"""

import base64
import datetime
import hashlib
import uuid
from dataclasses import dataclass

import streamlit as st

from findback_contracts.ai import OwnershipQuestionsResponse
from findback_contracts.detections import DetectedObject
from findback_contracts.enums import (
    DetectionStatus,
    ItemCategory,
    ItemType,
    PhotoCheckResult,
)
from findback_contracts.items import ChosenObject
from findback_contracts.limits import (
    CAMPUS_AREA_MAX,
    COLOR_MAX,
    DESCRIPTION_MAX,
    PHOTO_MAX_BYTES,
    PHOTO_REGIONS_MAX,
    QUESTION_MAX,
    QUESTION_MIN,
    QUESTIONS_MAX,
    SECRET_MAX,
    TITLE_MAX,
    TITLE_MIN,
)
from findback_contracts.photos import PhotoCheckResponse, PhotoRedactResponse
from findback_frontend import routes
from findback_frontend.api_client import ApiError, FindBackApi
from findback_frontend.presentation import (
    CATEGORY_LABELS,
    DETECTION_CAPTION,
    PREVIEW_TYPES,
    build_report,
    described_caption,
    error_text,
    fill_empty_fields,
    merge_questions,
    question_lines,
    ranked_objects,
    suggestion_caption,
)
from findback_frontend.session import open_api
from findback_frontend.ui import icons
from findback_frontend.ui.ai_help import (
    GEMINI_TERMS,
    LIMIT_TEXT,
    AiHelp,
    ai_help,
    features,
    forget_features,
)
from findback_frontend.ui.components import (
    note,
    page_header,
    sign_in_prompt,
    sub_heading,
)
from findback_frontend.ui.photo_tools import NOT_LISTED, Choice, blur_editor, object_picker

KEY_STATE = "report-idempotency-key"
CHECK_STATE = "report-photo-check"
PHOTO_STATE = "report-photo-approved"
CREATED_STATE = "report-created"
FOCUS_KEY = "report-focus"  # + photo digest: which detected object is being reported
BLUR_KEY = "report-blur"  # + photo digest: the blur editor
DESCRIBED_VALUES_STATE = "report-described-values"  # field -> text the last suggestion filled
LOW_CONFIDENCE = (
    "The AI is not sure what this object is (the photo may be unclear or the object small). "
    "Nothing was filled in: please describe it yourself, or choose another object."
)
CHOOSE_OBJECT_FIRST = "Choose the object you are reporting on the photo first."
CATEGORY_MISSING = "Choose a category."
SUGGESTED_CATEGORY_STATE = "report-suggested-category"  # from "Suggest details"
KIND_KEY = "report-kind"  # the "What happened?" choice; the dashboard can preset it
HEADERS: dict[object, tuple[str, str]] = {
    None: ("Report an item", "Tell people what you lost or found. It takes about a minute."),
    ItemType.LOST: (
        "Report a lost item",
        "Describe what you lost and where. People nearby who find it will see your post.",
    ),
    ItemType.FOUND: (
        "Report a found item",
        "Describe what you found. Keep one detail private so the owner can prove it is theirs.",
    ),
}
QUESTIONS_KEY = "report-questions"  # the questions text box
SUGGESTED_STATE = "report-suggested"  # the last OwnershipQuestionsResponse
PENDING_STATE = "report-questions-pending"  # merged questions, written before the box is drawn
DESCRIBED_STATE = "report-described"  # the caption of the last photo description
DESCRIBE_NOTICE_STATE = "report-describe-notice"  # (kind, text) shown once by the button
DETAILS_PENDING_STATE = "report-details-pending"  # described fields, written before the form
CATEGORY_KEY = "report-category"
CATEGORY_PENDING_STATE = "report-category-pending"  # a detected category the user chose
TITLE_KEY = "report-title"
COLOR_KEY = "report-color"
DESCRIPTION_KEY = "report-description"
FIELD_KEYS = {"title": TITLE_KEY, "color": COLOR_KEY, "description": DESCRIPTION_KEY}
DESCRIBE = "Suggest details from the photo"
DESCRIBE_CONSENT_KEY = "report-describe-cloud-consent"
DESCRIBE_CONSENT_RESET = "report-describe-consent-reset"  # untick before the form is drawn
DESCRIBE_CONSENT = "Allow cloud AI help for this suggestion"
DESCRIBE_CONSENT_HELP = (
    "Only the approved, blurred thumbnail is sent to the cloud AI (Google Gemini), and "
    "only if the server's own AI cannot answer, for this suggestion only. Without this "
    "box the photo never leaves the FindBack server."
)
DESCRIBE_CLOUD = (
    "Sends the blurred photo of the object you chose, and nothing else, to Google Gemini to "
    "suggest a title, category, colour and description. You review everything. " + GEMINI_TERMS
)
DESCRIBE_SERVER = "Runs on the FindBack server: the photo is not sent anywhere else."
DESCRIBE_OFF = (
    "Photo suggestions are not available on this site right now. Fill in the details below."
)
QUESTIONS_CLOUD = (
    "Sends the title and description above to Google Gemini. Your private details are never sent."
)
DESCRIBE_UNAVAILABLE = (
    "Describing a photo needs an AI that reads photos, and none is available on this "
    "server right now. Please fill in the details yourself."
)
DESCRIBE_NO_ANSWER = (
    "The photo AI did not answer this time. This usually passes quickly: wait a moment and "
    "press the button again, or fill in the details yourself."
)
CHECK_OK = "The server check found nothing private. Please still review it."
CHECK_OK_BUT_MARKED = (
    "The AI check found nothing private, but the server marked areas that may show a "
    "person or a face. Review them below before approving the photo."
)
TOO_MANY_REGIONS = f"At most {PHOTO_REGIONS_MAX} blur areas. Remove some first."
PREVIEW_CAPTION = (
    "This editor runs in your browser. The server applies the blur, and only the small "
    "blurred thumbnail is published: the original photo is never stored."
)
UNDECIDED = (
    "Suggested areas that are not blurred: {count}. Accept those that show a person, a face, a "
    "document or a code; otherwise you can go on."
)
PHOTO_TYPES = ["jpg", "jpeg", "png"]
STEPS = (
    ("Sign in", "Your account"),
    ("Photo", "Optional, checked"),
    ("Details", "What, where, when"),
    ("Publish", "Visible to everyone"),
)
GUIDANCE = (
    '<div class="fb-sub"><div class="num">✓</div><div><h4>Good reports get items back</h4>'
    '</div></div><div class="fb-list">'
    f"<div>{icons.TAG}Name the item plainly: “Black wireless earbuds”.</div>"
    f"<div>{icons.PIN}Say where: building, floor, room.</div>"
    f"<div>{icons.CALENDAR}Give the day it was lost or found.</div>"
    f"<div>{icons.LOCK}Keep one detail private to check claims.</div></div>"
    '<div style="border-top:1px solid #e3e9f2;margin:1rem 0"></div>'
    f'<div class="fb-sub"><div class="num">{icons.SHIELD}</div><div><h4>Your privacy</h4>'
    '</div></div><div class="fb-list">'
    f"<div>{icons.CARD}Photos of IDs and bank cards are refused.</div>"
    f"<div>{icons.EYE_OFF}Possibly private areas can be blurred.</div>"
    f"<div>{icons.IMAGE}The original photo is never stored.</div></div>"
)


@dataclass(frozen=True)
class CheckedPhoto:
    digest: str
    result: PhotoCheckResponse


@dataclass(frozen=True)
class ApprovedPhoto:
    digest: str
    result: PhotoRedactResponse


def stepper(current: int, done: frozenset[int] = frozenset()) -> str:
    """The progress bar above the form: ``done`` steps are ticked, ``current`` is highlighted."""
    parts = []
    for index, (title, hint) in enumerate(STEPS):
        state = "done" if index in done else "now" if index == current else ""
        mark = "✓" if index in done else str(index + 1)
        parts.append(
            f'<div class="fb-step {state}"><b>{mark}</b>'
            f"<div>{title}<small>{hint}</small></div></div>"
        )
    return f'<div class="fb-steps">{"".join(parts)}</div>'


def sign_in_gate(api: FindBackApi) -> str | None:
    """The signed-in user's name, or None after showing how to sign in."""
    if api.signed_in:
        try:
            return api.me().display_name
        except ApiError as error:
            if error.code != "unauthenticated":
                st.error(error_text(error))
                return None
    with st.container(key="fbpanel-signin"):
        sign_in_prompt(
            "Sign in to report an item",
            "Reporting needs an account, so that only you can edit or close your post.",
        )
    return None


def show_approved(result: PhotoRedactResponse) -> PhotoRedactResponse:
    picture, text = st.columns([1, 1.6], gap="medium", vertical_alignment="center")
    picture.image(result.thumbnail_data_url, caption="Approved thumbnail", width="stretch")
    with text:
        st.success("Photo approved. Only this blurred thumbnail will be published.")
        st.caption("To use another photo, remove this one and add the new photo.")
    return result


def photo_step(api: FindBackApi) -> PhotoRedactResponse | None:
    """Upload, automatic check, user review, blur. Returns the approved thumbnail."""
    sub_heading(
        "2",
        "Add a photo (optional)",
        "Checked by the server, reviewed by you and blurred before anything is published.",
    )
    upload = st.file_uploader("Add a photo of the item", type=PHOTO_TYPES)
    if upload is None:
        for state in (
            CHECK_STATE,
            PHOTO_STATE,
            DESCRIBED_STATE,
            SUGGESTED_CATEGORY_STATE,
            DESCRIBED_VALUES_STATE,
        ):
            st.session_state.pop(state, None)
        return None
    photo = upload.getvalue()
    if len(photo) > PHOTO_MAX_BYTES:
        st.error("This photo is larger than 10 MB.")
        return None
    digest = hashlib.sha256(photo).hexdigest()
    content_type = upload.type or "image/jpeg"

    approved = st.session_state.get(PHOTO_STATE)
    if isinstance(approved, ApprovedPhoto) and approved.digest == digest:
        shown = show_approved(approved.result)
        checked = st.session_state.get(CHECK_STATE)
        if isinstance(checked, CheckedPhoto) and checked.digest == digest:
            with st.expander("Change which object is described"):
                choose_object(digest, checked.result, photo_src(photo, content_type))
        return shown

    checked = st.session_state.get(CHECK_STATE)
    if not (isinstance(checked, CheckedPhoto) and checked.digest == digest):
        if not st.button("Check this photo", type="primary", icon=":material/policy:"):
            st.caption("The photo is checked by the server first. It is not stored.")
            return None
        try:
            checked = CheckedPhoto(digest, api.check_photo(photo, upload.name, content_type))
        except ApiError as error:
            st.error(error_text(error))
            return None
        st.session_state[CHECK_STATE] = checked

    check = checked.result
    if check.result is PhotoCheckResult.ID_OR_CARD:
        st.error("This looks like an ID document or a bank card. It cannot be published.")
        return None
    if check.result is PhotoCheckResult.UNAVAILABLE:
        st.warning(
            "The automatic privacy check is unavailable on this site. Please look for faces, "
            "documents and numbers yourself before approving the photo."
        )
    elif check.result is PhotoCheckResult.SENSITIVE:
        st.warning(check.advice or "This photo may show something private. Blur it first.")
    elif check.suggested_regions:
        # The AI found nothing, but the face finder or object detection marked areas (a
        # person, a face): never say "nothing private" above "blur the marked areas".
        st.warning(CHECK_OK_BUT_MARKED)
    else:
        note(CHECK_OK, icons.CHECK)
    src = photo_src(photo, content_type)
    choose_object(digest, check, src)
    st.html(
        f'<div class="fb-fact" style="margin-top:1.1rem">{icons.EYE_OFF}Hide private parts</div>'
        '<p class="fb-lead">Drag on the photo to blur a face, a document, a card number or a '
        "name tag. Drag an area to move it and use its corners to resize it."
        + (
            " Orange dashed areas are only suggestions: accept the right ones, ignore the others."
            if check.suggested_regions
            else ""
        )
        + "</p>"
    )
    blurred = blur_editor(
        f"{BLUR_KEY}-{digest}",
        digest,
        src,
        check.width,
        check.height,
        check.suggested_regions,
        PHOTO_REGIONS_MAX,
    )
    chosen = blurred.regions
    if blurred.undecided:
        st.warning(UNDECIDED.format(count=blurred.undecided), icon=":material/visibility:")
    st.caption(PREVIEW_CAPTION)
    # wrap: in a column Streamlit cuts long labels with an ellipsis (seen in Chrome).
    reviewed = st.checkbox(
        "I reviewed this photo: it shows no face, document or card number.", wrap=True
    )
    approve = st.button(
        "Approve photo", disabled=not reviewed, type="primary", icon=":material/verified:"
    )
    if not approve:
        return None
    if len(chosen) > PHOTO_REGIONS_MAX:
        st.error(TOO_MANY_REGIONS)
        return None
    try:
        result = api.redact_photo(photo, upload.name, content_type, check.check_token, chosen)
    except ApiError as error:
        st.error(error_text(error))
        return None
    st.session_state[PHOTO_STATE] = ApprovedPhoto(digest, result)
    return show_approved(result)


def photo_src(photo: bytes, content_type: str) -> str:
    """The uploaded photo as a ``data:`` URL for the in-page tools (never stored)."""
    mime = content_type if content_type in PREVIEW_TYPES else "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(photo).decode('ascii')}"


def choose_object(digest: str, check: PhotoCheckResponse, src: str) -> None:
    """Which object the user is reporting. Suggestions then describe only it.

    Two or more objects: the user clicks one (no preselection), draws a box around an item
    that was not found, or takes the whole photo. One object is preselected. With nothing
    found the whole photo is used unless the user draws a box. This choice never approves
    or blurs anything.
    """
    objects = ranked_objects(check.detection)
    count = len(objects)
    if count > 1:
        text = f"{count} objects were found. Choose yours, so that suggestions describe only it."
    elif count:
        text = "One object was found. If it is not your item, draw a box around the right one."
    elif check.detection.status is DetectionStatus.OK:
        text = "No object was recognised. Draw a box around your item, or use the whole photo."
    else:
        text = "Draw a box around your item if the photo shows several things."
    st.html(
        f'<div class="fb-fact">{icons.SEARCH}Which object are you reporting?</div>'
        f'<p class="fb-lead">{text}</p>'
    )
    key = f"{FOCUS_KEY}-{digest}"
    choice = object_picker(key, src, objects, check.width, check.height, current_choice(digest))
    if choice is not None:
        st.session_state[key + "-value"] = choice
    if needs_object_choice():
        st.info("Choose the object you lost or found.")
    if count:
        st.caption(DETECTION_CAPTION)


def current_choice(digest: str) -> Choice | None:
    """The saved choice for this photo, or the one that needs no question."""
    saved = st.session_state.get(f"{FOCUS_KEY}-{digest}-value")
    if isinstance(saved, Choice):
        return saved
    checked = st.session_state.get(CHECK_STATE)
    if not isinstance(checked, CheckedPhoto) or checked.digest != digest:
        return None
    count = len(ranked_objects(checked.result.detection))
    return None if count > 1 else Choice(0 if count else NOT_LISTED)


def _checked_choice() -> tuple[CheckedPhoto, Choice | None] | None:
    checked = st.session_state.get(CHECK_STATE)
    if not isinstance(checked, CheckedPhoto):
        return None
    return checked, current_choice(checked.digest)


def needs_object_choice() -> bool:
    """Two or more objects were detected and the user has not chosen yet."""
    found = _checked_choice()
    return found is not None and found[1] is None


def selected_object() -> DetectedObject | None:
    """The detected object chosen for the photo being reported, if it is one."""
    found = _checked_choice()
    if found is None or found[1] is None or found[1].selected < 0:
        return None
    objects = ranked_objects(found[0].result.detection)
    index = found[1].selected
    return objects[index] if index < len(objects) else None


def selected_focus() -> ChosenObject | None:
    """What the post is about: the chosen object, the drawn box, or (None) the whole photo.

    Suggestions describe only this, and the published post outlines only this.
    """
    chosen = selected_object()
    if chosen is not None:
        return ChosenObject(label=chosen.label, box=chosen.box)
    found = _checked_choice()
    if found is None or found[1] is None or found[1].box is None:
        return None
    return ChosenObject(box=found[1].box)


def detected_category() -> ItemCategory | None:
    """The category of the chosen detected object, if it has one."""
    chosen = selected_object()
    return None if chosen is None else chosen.category_hint


def add_suggestions(
    api: FindBackApi, title: str, description: str, current: str, *, cloud_consent: bool = False
) -> None:
    """Ask for suggested questions and add the new ones after the user's own."""
    try:
        result = api.ownership_questions(title, description, cloud_consent=cloud_consent)
    except ApiError as error:
        st.error(error_text(error))
        return
    except ValueError:  # the shared contract refused the title or description
        st.warning(
            f"Add a title of {TITLE_MIN} to {TITLE_MAX} characters first, then ask for suggestions."
        )
        return
    st.session_state[SUGGESTED_STATE] = result
    st.session_state[PENDING_STATE] = merge_questions(question_lines(current), result.questions)
    st.rerun()


def show_suggestions() -> None:
    result = st.session_state.get(SUGGESTED_STATE)
    if not isinstance(result, OwnershipQuestionsResponse) or not result.questions:
        return
    st.caption(suggestion_caption(result))
    for question in result.questions:
        st.text(f"• {question}")  # plain text: a model's answer is never rendered as markup


def describe_details(
    api: FindBackApi,
    photo: PhotoRedactResponse,
    current: dict[str, str],
    *,
    cloud_only: bool = False,
) -> None:
    """Ask for details of the approved thumbnail; fill only the fields still empty.

    The consent covers this request only: it is withdrawn before the form is drawn again,
    whatever the answer.
    """
    consent = cloud_only or st.session_state.get(DESCRIBE_CONSENT_KEY) is True
    st.session_state[DESCRIBE_CONSENT_RESET] = True
    chosen = selected_object()
    focus = selected_focus()
    try:
        suggestion = api.describe_photo(
            photo.thumbnail_data_url, photo.approval_token, cloud_consent=consent, focus=focus
        )
    except ApiError as error:
        # Shown next to the button on the next run, not below "Publish report", where it
        # was easy to miss (Chrome, 2026-12-17).
        forget_features()
        if error.code == "temporarily_unavailable":
            known = features(api)  # does the server have an AI for photos at all?
            has_ai = known is not None and (known.server_photo_ai or known.cloud_ai)
            text = DESCRIBE_NO_ANSWER if has_ai else DESCRIBE_UNAVAILABLE
            st.session_state[DESCRIBE_NOTICE_STATE] = ("info", text)
        else:
            st.session_state[DESCRIBE_NOTICE_STATE] = ("error", error_text(error))
        st.rerun()
    if suggestion.confidence == "low":
        st.session_state[DESCRIBE_NOTICE_STATE] = ("info", LOW_CONFIDENCE)
        st.rerun()
    # A field still holding the previous suggestion, unedited, counts as empty: choosing
    # another object and asking again then describes that object. Text the user typed or
    # edited is never replaced.
    last = st.session_state.get(DESCRIBED_VALUES_STATE)
    last = last if isinstance(last, dict) else {}
    untouched = {
        name: ("" if value.strip() and value == last.get(name) else value)
        for name, value in current.items()
    }
    merged = fill_empty_fields(untouched, suggestion)
    filled = dict(merged.filled)
    brand = suggestion.brand.strip()
    if brand and "description" in filled and brand.lower() not in filled["description"].lower():
        filled["description"] = f"{filled['description']} Visible brand: {brand}."[:DESCRIPTION_MAX]
    st.session_state[DESCRIBED_VALUES_STATE] = {
        name: value for name, value in {**last, **filled}.items() if name in current
    }
    st.session_state[DESCRIBED_STATE] = described_caption(suggestion, merged, chosen)
    # The category box is filled too, unless the user picked a category themselves.
    previous = st.session_state.get(SUGGESTED_CATEGORY_STATE)
    if st.session_state.get(CATEGORY_KEY) in (None, previous):
        st.session_state[CATEGORY_PENDING_STATE] = suggestion.category
    st.session_state[SUGGESTED_CATEGORY_STATE] = suggestion.category
    st.session_state[DETAILS_PENDING_STATE] = filled
    st.rerun()


def apply_pending() -> None:
    """Write merged suggestions into their boxes before the boxes are drawn."""
    pending = st.session_state.pop(PENDING_STATE, None)
    if isinstance(pending, list):
        st.session_state[QUESTIONS_KEY] = "\n".join(pending)
    category = st.session_state.pop(CATEGORY_PENDING_STATE, None)
    if isinstance(category, ItemCategory):
        st.session_state[CATEGORY_KEY] = category
    if st.session_state.pop(DESCRIBE_CONSENT_RESET, False):
        st.session_state[DESCRIBE_CONSENT_KEY] = False
    details = st.session_state.pop(DETAILS_PENDING_STATE, None)
    if isinstance(details, dict):
        for name, value in details.items():
            if name in FIELD_KEYS and isinstance(value, str):
                st.session_state[FIELD_KEYS[name]] = value


def details_form(api: FindBackApi, photo: PhotoRedactResponse | None) -> dict[str, object] | None:
    sub_heading("3", "Describe the item", "Clear details help the right person recognise it.")
    apply_pending()
    suggested = st.session_state.get(SUGGESTED_CATEGORY_STATE) if photo is not None else None
    from_ai = isinstance(suggested, ItemCategory)
    hinted = suggested if isinstance(suggested, ItemCategory) else None
    if hinted is None and photo is not None:
        hinted = detected_category()
    photo_help = ai_help(api, photo=True)
    text_help = ai_help(api)
    # Outside the form: the answer changes the form at once, not only when it is sent.
    kind = st.radio(
        "What happened?",
        [ItemType.LOST, ItemType.FOUND],
        format_func=lambda value: (
            "I lost something" if value is ItemType.LOST else "I found something"
        ),
        horizontal=True,
        key=KIND_KEY,
    )
    with st.form("report-form", border=False):
        describe = False
        use_hint = False
        if photo is not None:
            described = st.session_state.get(DESCRIBED_STATE)
            if isinstance(described, str):
                st.caption(described)
            if photo_help in {AiHelp.OFF, AiHelp.LIMIT}:
                note(LIMIT_TEXT if photo_help is AiHelp.LIMIT else DESCRIBE_OFF)
            else:
                waiting = needs_object_choice()
                describe = st.form_submit_button(
                    DESCRIBE,
                    icon=":material/auto_awesome:",
                    disabled=waiting,
                    help="Only empty fields are filled. Nothing you wrote is replaced.",
                )
                if waiting:
                    st.caption(CHOOSE_OBJECT_FIRST)
                if photo_help is AiHelp.CHOICE:
                    st.checkbox(
                        DESCRIBE_CONSENT, key=DESCRIBE_CONSENT_KEY, help=DESCRIBE_CONSENT_HELP
                    )
                else:
                    st.caption(DESCRIBE_CLOUD if photo_help is AiHelp.CLOUD else DESCRIBE_SERVER)
            notice = st.session_state.pop(DESCRIBE_NOTICE_STATE, None)
            if isinstance(notice, tuple):
                (st.info if notice[0] == "info" else st.error)(notice[1])
        title = st.text_input(
            "Title", max_chars=TITLE_MAX, placeholder="e.g. Black wireless earbuds", key=TITLE_KEY
        )
        left, right = st.columns(2)
        # No preselected category: Electronics (the first) was taken by default far too
        # often. ``index`` only when the box has no value yet (else Streamlit warns).
        category: ItemCategory | None
        if CATEGORY_KEY in st.session_state:  # set already: no index, or Streamlit warns
            category = left.selectbox(
                "Category",
                list(ItemCategory),
                format_func=lambda value: CATEGORY_LABELS[value],
                key=CATEGORY_KEY,
                placeholder="Choose a category",
            )
        else:
            category = left.selectbox(
                "Category",
                list(ItemCategory),
                index=None,
                format_func=lambda value: CATEGORY_LABELS[value],
                key=CATEGORY_KEY,
                placeholder="Choose a category",
            )
        if hinted is not None and hinted is not category:
            use_hint = left.form_submit_button(
                f"Use {'suggested' if from_ai else 'detected'} category: {CATEGORY_LABELS[hinted]}",
                icon=":material/auto_fix_high:",
                help=(
                    "Suggested from your photo. Check it: a hint, not a decision."
                    if from_ai
                    else "Suggested by object detection on your photo. A hint, not a decision."
                ),
            )
        color = right.text_input(
            "Colour", max_chars=COLOR_MAX, placeholder="e.g. Black", key=COLOR_KEY
        )
        st.html(
            '<div class="fb-fact" style="margin-top:.4rem">' + icons.PIN + "Where and when</div>"
        )
        left, right = st.columns(2)
        area = left.text_input(
            "Location", max_chars=CAMPUS_AREA_MAX, placeholder="e.g. Central station, platform 2"
        )
        day = right.date_input("Date", value=datetime.date.today(), max_value=datetime.date.today())
        description = st.text_area(
            "Description",
            max_chars=DESCRIPTION_MAX,
            placeholder="Brand, size, stickers, contents…",
            key=DESCRIPTION_KEY,
        )
        st.html('<div class="fb-fact" style="margin-top:.4rem">' + icons.LOCK + "Private</div>")
        secret = st.text_area(
            "Private details (optional, never shown publicly)",
            max_chars=SECRET_MAX,
            help=(
                "Something only the real owner would know. Used to check claims."
                if kind is ItemType.FOUND
                else "Something only you know about it, to prove it is yours. Only you see it."
            ),
        )
        # Only the finder asks: a lost post cannot be claimed, so nobody would answer.
        questions = ""
        suggest = False
        if kind is ItemType.FOUND:
            st.html(
                '<div class="fb-fact" style="margin-top:.4rem">'
                + icons.SHIELD
                + "Ownership questions</div>"
            )
            show_suggestions()
            questions = st.text_area(
                "Ownership questions (optional, one per line)",
                key=QUESTIONS_KEY,
                placeholder="e.g. What sticker is on the lid?",
                help=(
                    "Asked to anyone who claims a found item; you compare their answers with "
                    f"your private details. At most {QUESTIONS_MAX}, each {QUESTION_MIN} to "
                    f"{QUESTION_MAX} characters. Edit or delete any suggestion."
                ),
            )
            suggest = st.form_submit_button(
                "Suggest ownership questions", icon=":material/lightbulb:"
            )
            if text_help is AiHelp.CLOUD:
                st.caption(QUESTIONS_CLOUD)
        publish = st.form_submit_button(
            "Publish report", type="primary", icon=":material/send:", width="stretch"
        )
    if use_hint and hinted is not None:
        st.session_state[CATEGORY_PENDING_STATE] = hinted
        st.rerun()
    if describe and photo is not None:
        describe_details(
            api,
            photo,
            {"title": title, "color": color, "description": description},
            cloud_only=photo_help is AiHelp.CLOUD,
        )
        return None
    if suggest:
        add_suggestions(api, title, description, questions, cloud_consent=text_help is AiHelp.CLOUD)
        return None
    if not publish:
        return None
    if category is None:
        st.error(CATEGORY_MISSING)
        return None
    fields: dict[str, object] = {
        "type": kind,
        "title": title,
        "category": category,
        "color": color,
        "campusArea": area,
        "date": day.isoformat() if isinstance(day, datetime.date) else "",
        "description": description,
        "expectedDetails": secret,
        "questions": question_lines(questions),
    }
    if photo is not None:
        fields["thumbnailDataUrl"] = photo.thumbnail_data_url
        fields["approvalToken"] = photo.approval_token
        focus = selected_focus()
        if focus is not None:
            fields["chosenObject"] = focus.model_dump(by_alias=True, exclude_none=True)
    return fields


def start_report(kind: ItemType) -> None:
    """Open the report page with "I lost" or "I found" already chosen."""
    st.session_state.pop(CREATED_STATE, None)
    st.session_state[KIND_KEY] = kind
    routes.go(routes.REPORT)


def _header() -> None:
    kind = st.session_state.get(KIND_KEY)
    title, text = HEADERS.get(kind, HEADERS[None])
    page_header(title, text, icons.TAG, ("My activity", "Report"))


def published(item_id: str) -> None:
    """What to do next. The form is not drawn, so the next report starts empty."""
    st.html(stepper(len(STEPS), frozenset(range(len(STEPS)))))
    with st.container(key="fbpanel-created", horizontal_alignment="center"):
        st.html(
            f'<div class="fb-signin"><div class="fb-signin-ico">{icons.CHECK}</div>'
            "<h3>Your report is published</h3><p>Everyone can see it now. You are notified when "
            "someone claims it, and you can edit or close it on My posts.</p></div>"
        )
        with st.container(horizontal=True, horizontal_alignment="center"):
            if st.button("View my report", type="primary", icon=":material/arrow_forward:"):
                st.session_state.pop(CREATED_STATE, None)
                routes.go(routes.ITEM, item_id)
            if st.button("Report another item", icon=":material/add_circle:"):
                st.session_state.pop(CREATED_STATE, None)
                st.rerun()


def render() -> None:
    _header()
    created = st.session_state.get(CREATED_STATE)
    if isinstance(created, str):
        published(created)
        return
    progress = st.empty()
    main, side = st.columns([2.2, 1], gap="large")
    with side, st.container(key="fbpanel-guide"):
        st.html(GUIDANCE)
    with main, open_api() as api:
        name = sign_in_gate(api)
        if name is None:
            progress.html(stepper(0))
            return
        st.caption(f"Signed in as {name}")
        with st.container(key="fbpanel-photo"):
            photo = photo_step(api)
        progress.html(stepper(2, frozenset({0, 1} if photo is not None else {0})))
        st.write("")
        with st.container(key="fbpanel-details"):
            fields = details_form(api, photo)
        if fields is None:
            return
        request, problems = build_report(fields)
        if request is None:
            for problem in problems:
                st.error(problem)
            return
        key = st.session_state.setdefault(KEY_STATE, str(uuid.uuid4()))
        try:
            item_id = api.create_item(request, key)
        except ApiError as error:
            st.error(error_text(error))
            return
    for state in (
        KEY_STATE,
        CHECK_STATE,
        PHOTO_STATE,
        QUESTIONS_KEY,
        SUGGESTED_STATE,
        DESCRIBED_STATE,
        SUGGESTED_CATEGORY_STATE,
        DESCRIBED_VALUES_STATE,
        CATEGORY_KEY,
    ):
        st.session_state.pop(state, None)
    st.session_state[CREATED_STATE] = item_id
    st.rerun()
