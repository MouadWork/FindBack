"""Report a lost or found item through ``POST /items``.

The optional photo follows the backend's privacy pipeline (architecture section 8.4):
``/photos/check`` first (ID or bank card photos are blocked), then the user reviews it
and ``/photos/redact`` blurs the chosen regions and returns the only thumbnail the
backend accepts, signed by an approval token. The original photo is never stored.

Ownership questions can be suggested by ``/ai/ownership-questions``. Only the public
title and description are sent, never the private details; the server keeps this task
on its local AI and answers with static templates when none is available. Suggestions
are added to an ordinary text box, so the user edits, keeps or deletes each one.
"""

import datetime
import hashlib
import uuid
from dataclasses import dataclass

import streamlit as st

from findback_contracts.ai import OwnershipQuestionsResponse
from findback_contracts.enums import ItemCategory, ItemType, PhotoCheckResult
from findback_contracts.limits import (
    CAMPUS_AREA_MAX,
    COLOR_MAX,
    DESCRIPTION_MAX,
    PHOTO_MAX_BYTES,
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
    build_report,
    error_text,
    merge_questions,
    question_lines,
    suggestion_caption,
)
from findback_frontend.session import config, open_api
from findback_frontend.ui import icons
from findback_frontend.ui.components import note, page_header, sub_heading

KEY_STATE = "report-idempotency-key"
CHECK_STATE = "report-photo-check"
PHOTO_STATE = "report-photo-approved"
CREATED_STATE = "report-created"
QUESTIONS_KEY = "report-questions"  # the questions text box
SUGGESTED_STATE = "report-suggested"  # the last OwnershipQuestionsResponse
PENDING_STATE = "report-questions-pending"  # merged questions, written before the box is drawn
PHOTO_TYPES = ["jpg", "jpeg", "png"]
STEPS = (
    ("Sign in", "Your account"),
    ("Photo", "Optional, checked"),
    ("Details", "What, where, when"),
    ("Publish", "Visible on campus"),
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
        sub_heading("1", "Sign in to report", "So that only you can manage your report.")
        note(
            "Reporting an item needs an account. This local demo uses the development "
            "sign-in of the Firebase emulator: pick any name, no password.",
            icons.LOCK,
        )
        st.write("")
        st.link_button(
            "Sign in (local demo)",
            config().dev_login_url,
            type="primary",
            icon=":material/login:",
        )
    return None


def show_approved(result: PhotoRedactResponse) -> PhotoRedactResponse:
    picture, text = st.columns([1, 1.6], gap="medium", vertical_alignment="center")
    picture.image(result.thumbnail_data_url, caption="Approved thumbnail", width=240)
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
        st.session_state.pop(CHECK_STATE, None)
        st.session_state.pop(PHOTO_STATE, None)
        return None
    photo = upload.getvalue()
    if len(photo) > PHOTO_MAX_BYTES:
        st.error("This photo is larger than 10 MB.")
        return None
    digest = hashlib.sha256(photo).hexdigest()
    content_type = upload.type or "image/jpeg"

    approved = st.session_state.get(PHOTO_STATE)
    if isinstance(approved, ApprovedPhoto) and approved.digest == digest:
        return show_approved(approved.result)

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
            "The automatic privacy check is unavailable (no AI provider is connected). "
            "Please review the photo yourself before approving it."
        )
    elif check.result is PhotoCheckResult.SENSITIVE:
        st.warning(check.advice or "This photo may show something private. Blur it first.")
    else:
        note("The server check found nothing private. Please still review it.", icons.CHECK)
    preview, review = st.columns([1, 1.6], gap="medium")
    preview.image(photo, caption="Your photo (not stored)", width=240)
    with review:
        st.html(
            '<div class="fb-fact">' + icons.EYE_OFF + "Your review</div>"
            '<p style="color:#4a5a70;font-size:.9rem;margin:.3rem 0 .6rem 0">Make sure no face, '
            "document, card number or name tag can be read. Only a blurred thumbnail is "
            "published.</p>"
        )
        regions = list(check.suggested_regions)
        blur = False
        if regions:
            blur = st.checkbox(
                f"Blur the {len(regions)} area(s) the server marked as possibly private",
                value=True,
            )
        reviewed = st.checkbox("I reviewed this photo: it shows no face, document or card number.")
        if not st.button(
            "Approve photo", disabled=not reviewed, type="primary", icon=":material/verified:"
        ):
            return None
    try:
        result = api.redact_photo(
            photo, upload.name, content_type, check.check_token, regions if blur else []
        )
    except ApiError as error:
        st.error(error_text(error))
        return None
    st.session_state[PHOTO_STATE] = ApprovedPhoto(digest, result)
    return show_approved(result)


def add_suggestions(api: FindBackApi, title: str, description: str, current: str) -> None:
    """Ask for suggested questions and add the new ones after the user's own."""
    try:
        result = api.ownership_questions(title, description)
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


def details_form(api: FindBackApi, photo: PhotoRedactResponse | None) -> dict[str, object] | None:
    sub_heading("3", "Describe the item", "Clear details help the right person recognise it.")
    pending = st.session_state.pop(PENDING_STATE, None)
    if isinstance(pending, list):
        st.session_state[QUESTIONS_KEY] = "\n".join(pending)
    with st.form("report-form", border=False):
        kind = st.radio(
            "What happened?",
            [ItemType.LOST, ItemType.FOUND],
            format_func=lambda value: (
                "I lost something" if value is ItemType.LOST else "I found something"
            ),
            horizontal=True,
        )
        title = st.text_input(
            "Title", max_chars=TITLE_MAX, placeholder="e.g. Black wireless earbuds"
        )
        left, right = st.columns(2)
        category = left.selectbox(
            "Category", list(ItemCategory), format_func=lambda value: CATEGORY_LABELS[value]
        )
        color = right.text_input("Colour", max_chars=COLOR_MAX, placeholder="e.g. Black")
        st.html(
            '<div class="fb-fact" style="margin-top:.4rem">' + icons.PIN + "Where and when</div>"
        )
        left, right = st.columns(2)
        area = left.text_input(
            "Campus area", max_chars=CAMPUS_AREA_MAX, placeholder="e.g. Main library, 2nd floor"
        )
        day = right.date_input("Date", value=datetime.date.today(), max_value=datetime.date.today())
        description = st.text_area(
            "Description", max_chars=DESCRIPTION_MAX, placeholder="Brand, size, stickers, contents…"
        )
        st.html('<div class="fb-fact" style="margin-top:.4rem">' + icons.LOCK + "Private</div>")
        secret = st.text_area(
            "Private details (optional, never shown publicly)",
            max_chars=SECRET_MAX,
            help="Something only the real owner would know. Used to check claims.",
        )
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
        suggest = st.form_submit_button("Suggest ownership questions", icon=":material/lightbulb:")
        publish = st.form_submit_button(
            "Publish report", type="primary", icon=":material/send:", width="stretch"
        )
    if suggest:
        add_suggestions(api, title, description, questions)
        return None
    if not publish:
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
    return fields


def render() -> None:
    page_header(
        "Report an item",
        "Tell the campus what you lost or found. It takes about a minute.",
        icons.TAG,
    )
    progress = st.empty()
    created = st.session_state.get(CREATED_STATE)
    if isinstance(created, str):
        with st.container(key="fbpanel-created"):
            st.success("Your report is published.", icon=":material/check_circle:")
            if st.button("View my report", type="primary", icon=":material/arrow_forward:"):
                st.session_state.pop(CREATED_STATE, None)
                routes.go(routes.ITEM, created)
        st.write("")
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
    for state in (KEY_STATE, CHECK_STATE, PHOTO_STATE, QUESTIONS_KEY, SUGGESTED_STATE):
        st.session_state.pop(state, None)
    st.session_state[CREATED_STATE] = item_id
    st.rerun()
