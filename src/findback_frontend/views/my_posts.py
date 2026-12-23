"""My posts (``/me/items``): edit, mark returned, delete, and private proof notes.

Every change goes through the owner-only endpoints, which check ownership again. The
proof notes are read only when the owner asks for them and are never shown to others.
"""

import datetime
from collections import Counter
from html import escape

import streamlit as st

from findback_contracts.enums import ClaimStatus, ItemCategory, ItemStatus, ItemType
from findback_contracts.items import ItemPublic
from findback_contracts.limits import (
    CAMPUS_AREA_MAX,
    COLOR_MAX,
    DESCRIPTION_MAX,
    SECRET_MAX,
    TITLE_MAX,
)
from findback_frontend import routes
from findback_frontend.api_client import ApiError, FindBackApi
from findback_frontend.presentation import (
    CATEGORY_LABELS,
    build_update,
    error_text,
    iso_day,
    posted_on,
    question_lines,
    returned_update,
)
from findback_frontend.session import open_api
from findback_frontend.ui import icons
from findback_frontend.ui.components import (
    badges,
    empty_state,
    note,
    page_header,
    picture,
    pill,
)
from findback_frontend.views.claims import signed_in_user

NOTICE = "my-posts-notice"
CONFIRM = "my-posts-confirm"  # (action, item id) waiting for confirmation
# The tab the user chose last, "open" or "returned". Untracked tabs went back to "Open" on
# every rerun, hiding a Delete confirmation or proof notes asked for on "Returned"
# (Chrome, Phase 12). Tracked by name: the labels carry counts, which change.
TAB = "my-posts-tab"
TABS = "my-posts-tabs"


def _done(message: str) -> None:
    st.session_state.pop(CONFIRM, None)
    st.session_state[NOTICE] = message
    st.rerun()


def _remember_tab() -> None:
    chosen = st.session_state.get(TABS)
    st.session_state[TAB] = "returned" if str(chosen).startswith("Returned") else "open"


def _date_of(item: ItemPublic) -> datetime.date:
    try:
        return datetime.date.fromisoformat(item.date)
    except ValueError:
        return datetime.datetime.now(tz=datetime.UTC).date()


def edit_form(api: FindBackApi, item: ItemPublic) -> None:
    with st.form(f"edit-{item.id}", border=False):
        title = st.text_input("Title", item.title, max_chars=TITLE_MAX, key=f"title-{item.id}")
        categories = list(ItemCategory)
        category = st.selectbox(
            "Category",
            categories,
            index=categories.index(item.category),
            format_func=lambda value: CATEGORY_LABELS[value],
            key=f"category-{item.id}",
        )
        color = st.text_input("Colour", item.color, max_chars=COLOR_MAX, key=f"color-{item.id}")
        area = st.text_input(
            "Location", item.campus_area, max_chars=CAMPUS_AREA_MAX, key=f"area-{item.id}"
        )
        day = st.date_input("Date", _date_of(item), key=f"date-{item.id}")
        description = st.text_area(
            "Description", item.description, max_chars=DESCRIPTION_MAX, key=f"desc-{item.id}"
        )
        questions = "\n".join(item.questions)
        if item.type is ItemType.FOUND:  # a lost post cannot be claimed: nobody answers them
            questions = st.text_area(
                "Ownership questions (one per line)",
                questions,
                key=f"questions-{item.id}",
                help="A claimant must answer these. Changing them does not affect sent claims.",
            )
        if not st.form_submit_button("Save changes", type="primary", icon=":material/save:"):
            return
    fields = {
        "title": title,
        "category": category,
        "color": color,
        "campus_area": area,
        "date": iso_day(day, item.date),
        "description": description,
        "questions": question_lines(questions),
    }
    request, problems = build_update(item, fields)
    if request is None:
        for problem in problems:
            st.error(problem)
        return
    try:
        api.update_item(item.id, request)
    except ApiError as error:
        st.error(error_text(error))
        return
    _done(f"Saved your changes to “{item.title}”.")


def secret_panel(api: FindBackApi, item: ItemPublic) -> None:
    if not st.toggle("Show my private proof notes", key=f"show-secret-{item.id}"):
        st.caption("Details only the real owner would know. Claimants never see them.")
        return
    try:
        secret = api.item_secret(item.id)
    except ApiError as error:
        st.error(error_text(error))
        return
    with st.form(f"secret-{item.id}", border=False):
        text = st.text_area(
            "Private proof notes",
            secret.expected_details,
            max_chars=SECRET_MAX,
            key=f"secret-text-{item.id}",
        )
        if not st.form_submit_button("Save notes", icon=":material/lock:"):
            return
    try:
        api.update_item_secret(item.id, text)
    except ApiError as error:
        st.error(error_text(error))
        return
    _done("Your private proof notes were saved.")


def _confirm(api: FindBackApi, item: ItemPublic, action: str) -> None:
    if action == "delete":
        st.warning(
            "Delete this post for good? Its private notes go too. Claims and chats about it "
            "stay with the people in them."
        )
        label = "Yes, delete it"
    else:
        st.warning("Mark this item as returned? This cannot be undone.")
        label = "Yes, it was returned"
    yes, no = st.columns(2)
    if yes.button(label, key=f"yes-{action}-{item.id}", type="primary"):
        try:
            if action == "delete":
                api.delete_item(item.id)
            else:
                api.update_item(item.id, returned_update(item))
        except ApiError as error:
            st.error(error_text(error))
            return
        verb = "Deleted" if action == "delete" else "Marked as returned:"
        _done(f"{verb} “{item.title}”.")
    if no.button("Cancel", key=f"no-{action}-{item.id}"):
        st.session_state.pop(CONFIRM, None)
        st.rerun()


def post_panel(api: FindBackApi, item: ItemPublic, waiting: int) -> None:
    with st.container(key=f"fbpanel-post-{item.id}"):
        photo, body = st.columns([1, 3], gap="medium")
        photo.html(f'<div class="fb-photo">{picture(item)}</div>')
        with body:
            st.html(
                f'<div class="fb-badges">{badges(item)}</div>'
                f'<h3 class="fb-title">{escape(item.title)}</h3>'
            )
            if item.created_at:
                st.caption(f"Posted on {posted_on(item.created_at)}")
            if waiting:
                note(f"{waiting} claim(s) waiting for your decision.", icons.HELP)
            # wrap: in four columns Streamlit cut "Mark returned" at 1024 px and below
            # (Chrome, 2026-12-17); a wrapped label stays readable.
            actions = st.columns(4)
            if actions[0].button("View details", key=f"view-{item.id}", wrap=True):
                routes.go(routes.ITEM, item.id)
            if waiting and actions[1].button("Review claims", key=f"claims-{item.id}", wrap=True):
                routes.go(routes.CLAIMS)
            active = item.status is ItemStatus.ACTIVE
            if active and actions[2].button("Mark returned", key=f"return-{item.id}", wrap=True):
                st.session_state[CONFIRM] = ("return", item.id)
            if actions[3].button(
                "Delete", key=f"delete-{item.id}", icon=":material/delete:", wrap=True
            ):
                st.session_state[CONFIRM] = ("delete", item.id)
        pending = st.session_state.get(CONFIRM)
        if isinstance(pending, tuple) and pending[1] == item.id:
            _confirm(api, item, pending[0])
        if active:
            with st.expander("Edit details"):
                edit_form(api, item)
        else:
            st.caption("Returned items are closed and can no longer be edited.")
        if item.type is ItemType.FOUND:
            with st.expander("Private proof notes"):
                secret_panel(api, item)


def render() -> None:
    page_header(
        "My posts",
        "Edit, close or remove what you reported.",
        icons.BOX,
        ("My activity", "My posts"),
    )
    with open_api() as api:
        if signed_in_user(api, "Sign in to see your posts", "Only you can manage them.") is None:
            return
        notice = st.session_state.pop(NOTICE, None)
        if isinstance(notice, str):
            st.success(notice)
        with st.spinner("Loading your posts…"):
            try:
                items = api.my_items()
                received = api.claims_received()
            except ApiError as error:
                st.error(error_text(error))
                return
        if not items:
            if empty_state(
                "You have not posted anything yet",
                "Report something you lost or found and it appears here.",
                icons.TAG,
                action="Report a lost or found item",
            ):
                routes.go(routes.REPORT)
            return
        waiting = Counter(c.item_id for c in received if c.status is ClaimStatus.PENDING)
        active = [item for item in items if item.status is ItemStatus.ACTIVE]
        closed = [item for item in items if item.status is not ItemStatus.ACTIVE]
        pending = sum(waiting[item.id] for item in items)
        st.html(
            '<div class="fb-chips">'
            + pill(f"{len(active)} open", "info")
            + pill(f"{len(closed)} returned", "good")
            + pill(f"{pending} claim(s) waiting", "warn" if pending else "neutral")
            + "</div>"
        )
        labels = [f"Open · {len(active)}", f"Returned · {len(closed)}"]
        open_tab, closed_tab = st.tabs(
            labels,
            default=labels[1] if st.session_state.get(TAB) == "returned" else labels[0],
            key=TABS,
            on_change=_remember_tab,
        )
        with open_tab:
            if not active:
                st.caption("No open posts. Everything you reported has been returned.")
            for item in active:
                post_panel(api, item, waiting[item.id])
                st.write("")
        with closed_tab:
            if not closed:
                st.caption("Nothing returned yet. Mark a post returned once the hand-over is done.")
            for item in closed:
                post_panel(api, item, waiting[item.id])
                st.write("")
