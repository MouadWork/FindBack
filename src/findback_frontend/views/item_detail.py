"""One item, as anyone may see it (``GET /items/{id}``). Owner and secret never appear."""

from html import escape

import streamlit as st

from findback_contracts.enums import ItemStatus, ItemType
from findback_frontend import routes
from findback_frontend.api_client import ApiError
from findback_frontend.presentation import (
    CATEGORY_LABELS,
    DETECTED_ITEM_CAPTION,
    TYPE_LABELS,
    detection_lines,
    error_text,
    nice_date,
    posted_on,
    safe_thumbnail,
)
from findback_frontend.session import open_api
from findback_frontend.ui import icons
from findback_frontend.ui.components import (
    badges,
    crumbs,
    detection_chips,
    empty_state,
    fact,
    photo_viewer,
    sub_heading,
    timeline,
)
from findback_frontend.views.claims import claim_section
from findback_frontend.views.matches import show_matches
from findback_frontend.views.reporting import post_actions

OUTLINES_AT_FIRST = 3
ITEM_STEPS = ("Reported", "Open for claims", "Returned")


def facts(rows: list[tuple[str, str, str]]) -> None:
    """Label and value pairs, two per row. Values are user text, so they stay ``st.text``."""
    with st.container(key="fbfacts"):
        for start in range(0, len(rows), 2):
            columns = st.columns(2, gap="medium")
            for column, (label, icon, value) in zip(columns, rows[start : start + 2], strict=False):
                with column:
                    fact(label, icon)
                    st.text(value)


def render() -> None:
    item_id = st.query_params.get(routes.ITEM_QUERY, "")
    if not item_id:
        empty_state(
            "No item selected",
            "Pick an item on the Browse page to see its details.",
            icons.SEARCH,
        )
        if st.button("Browse items", icon=":material/search:"):
            routes.go(routes.BROWSE)
        return
    try:
        with open_api() as api:
            item = api.get_item(item_id)
    except ApiError as error:
        st.error(error_text(error))
        return

    st.html(crumbs(("Browse", f"{TYPE_LABELS[item.type]} item")))
    if st.button("Back to browse", icon=":material/arrow_back:", type="tertiary"):
        routes.go(routes.BROWSE)
    left, right = st.columns([1.1, 1.3], gap="large")
    with left:
        found = len(item.detection.objects) if item.detection is not None else 0
        outlined = bool(found) and safe_thumbnail(item.thumbnail_data_url) is not None
        # Many outlines hide the item itself: with more than a few they start switched off.
        shown = outlined and st.toggle(
            "Show detected objects", value=found <= OUTLINES_AT_FIRST, key=f"outlines-{item.id}"
        )
        st.html(photo_viewer(item, show_detections=shown))
    with right, st.container(key="fbpanel-summary"):
        st.html(f"<div>{badges(item)}</div>")
        st.html(f'<h2 class="fb-title">{escape(item.title)}</h2>')
        if item.created_at:
            st.caption(f"Posted on {posted_on(item.created_at)}")
        returned = item.status is ItemStatus.RETURNED
        st.html(timeline(ITEM_STEPS, 3 if returned else 1))
        rows = [
            ("Category", icons.TAG, CATEGORY_LABELS[item.category]),
            ("Colour", icons.PALETTE, item.color),
            ("Location", icons.PIN, item.campus_area),
            ("Date", icons.CALENDAR, nice_date(item.date)),
        ]
        if item.owner_name:
            rows.append(("Posted by", icons.USER, item.owner_name))
        facts(rows)

    st.write("")
    with st.container(key="fbpanel-description"):
        sub_heading("✎", "Description")
        st.text(item.description)
        if item.questions:
            st.write("")
            sub_heading("?", "Ownership questions", "A claimant must answer these privately.")
            for question in item.questions:
                st.text(f"• {question}")

    detected = detection_lines(item.detection)
    if detected:
        st.write("")
        with st.container(key="fbpanel-detected"):
            sub_heading("◎", "Detected in photo", DETECTED_ITEM_CAPTION)
            st.html(detection_chips(item.detection))

    if item.type is ItemType.FOUND:
        st.write("")
        with st.container(key="fbpanel-claim"):
            claim_section(item)

    st.write("")
    with st.container(key="fbpanel-matches"):
        show_matches(item.id)

    with open_api() as api:
        post_actions(api, item)
