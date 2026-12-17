"""Possible matches from ``POST /items/{id}/matches``. Nothing here is invented.

The backend ranks candidates with an AI provider only. When none answers it says
``matching_unavailable``, and this page says so plainly.
"""

import streamlit as st

from findback_contracts.enums import ItemStatus, ItemType
from findback_contracts.items import ItemPublic
from findback_contracts.matches import MatchResponse
from findback_contracts.search import ItemSearchFilters
from findback_frontend import routes
from findback_frontend.api_client import ApiError
from findback_frontend.presentation import TYPE_LABELS, error_text
from findback_frontend.session import open_api
from findback_frontend.ui import icons
from findback_frontend.ui.components import (
    empty_state,
    note,
    page_header,
    status_card,
    sub_heading,
    tile,
)

TIER_LABELS = {"strong": "Strong match", "possible": "Possible match", "weak": "Weak match"}


def show_matches(item_id: str) -> None:
    """Ranks on request; the answer is kept for this item so its buttons keep working."""
    sub_heading("⇄", "Possible matches", "Open posts of the opposite type, ranked on request.")
    state = f"matches-{item_id}"
    if st.button(
        "Find possible matches",
        key=f"match-{item_id}",
        type="primary",
        icon=":material/compare_arrows:",
    ):
        try:
            with open_api() as api:
                st.session_state[state] = api.rank_matches(item_id)
        except ApiError as failure:
            st.session_state[state] = failure
    result = st.session_state.get(state)
    if result is None:
        st.caption("Ranks open posts of the opposite type. Runs only when you ask.")
        return
    if isinstance(result, ApiError):
        if result.code == "matching_unavailable":
            st.warning(
                "Matching is unavailable: it needs an AI provider, and none is connected "
                "on this server yet. No result is guessed or invented."
            )
            note(
                "Meanwhile, browse the open posts by category and campus area: "
                "the search runs on the server without any AI.",
                icons.SEARCH,
            )
        else:
            st.error(error_text(result))
        return
    assert isinstance(result, MatchResponse)  # noqa: S101 (only these two are stored)
    if not result.matches:
        note("No open post of the opposite type looks like a candidate yet.")
        return
    if result.model:
        st.caption(f"Ranked by {result.model}")
    for match in result.matches:
        with st.container(key=f"fbmatch-{item_id}-{match.item_id}"):
            st.markdown(f"**{TIER_LABELS.get(match.tier.value, match.tier.value)}**")
            if match.reason:
                st.text(match.reason)
            if match.differences:
                st.caption("Differences:")
                st.text(match.differences)
            if st.button("Open this item", key=f"open-{item_id}-{match.item_id}"):
                routes.go(routes.ITEM, match.item_id)


def _label(item: ItemPublic) -> str:
    return f"{TYPE_LABELS[item.type]} · {item.title} · {item.campus_area}"


def render() -> None:
    page_header(
        "Matches",
        "Compare a lost report with found reports, or the other way round.",
        icons.SPARK,
        ("Discover", "Matches"),
    )
    status_card(
        "AI matching is not connected yet",
        "FindBack ranks possible matches with an AI provider on the server. None is "
        "connected yet, so a ranking request is answered as unavailable: FindBack shows "
        "that plainly and never guesses or invents a match.",
        "AI integration: not connected",
    )
    st.write("")
    flow = st.columns(3, gap="medium")
    flow[0].html(tile(icons.TAG, "1. Pick a post", "Choose any open lost or found post."))
    flow[1].html(
        tile(
            icons.SERVER,
            "2. Server compares",
            "Open posts of the opposite type are ranked on the server, on request only.",
        )
    )
    flow[2].html(
        tile(
            icons.LOCK,
            "3. Privacy kept",
            "Private details and claim answers are never sent to an AI provider.",
        )
    )
    st.write("")
    try:
        with open_api() as api:
            items = api.list_items(ItemSearchFilters(status=ItemStatus.ACTIVE))
    except ApiError as error:
        st.error(error_text(error))
        return
    if not items:
        empty_state("Nothing to match", "There are no open posts to match yet.", icons.LINK)
        return
    lost_first = sorted(items, key=lambda item: item.type is not ItemType.LOST)
    with st.container(key="fbpanel-pick"):
        choice = st.selectbox(
            "Choose a post",
            lost_first,
            index=None,
            format_func=_label,
            placeholder="Choose a post",
        )
        if choice is None:
            st.caption("Pick a lost or found post to look for possible matches.")
            return
        show_matches(choice.id)
