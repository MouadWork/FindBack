"""Browse: filters are sent to ``GET /items``; the backend does the searching."""

from typing import Literal

import streamlit as st

from findback_contracts.enums import ItemCategory, ItemStatus, ItemType
from findback_contracts.search import ItemSearchFilters
from findback_frontend import routes
from findback_frontend.api_client import ApiError
from findback_frontend.presentation import CATEGORY_LABELS, error_text
from findback_frontend.session import open_api
from findback_frontend.ui import icons
from findback_frontend.ui.components import empty_state, item_grid, page_header

TYPE_CHOICES: dict[str, ItemType | Literal["all"]] = {
    "All": "all",
    "Lost": ItemType.LOST,
    "Found": ItemType.FOUND,
}
STATUS_CHOICES: dict[str, ItemStatus | Literal["all"]] = {
    "Open": ItemStatus.ACTIVE,
    "Returned": ItemStatus.RETURNED,
    "All": "all",
}
CATEGORY_CHOICES: dict[str, ItemCategory | Literal["all"]] = {
    "All categories": "all",
    **{label: category for category, label in CATEGORY_LABELS.items()},
}


def filters_from_form() -> ItemSearchFilters | None:
    with st.container(key="fb-search"):
        query = st.text_input(
            "Search",
            placeholder="Search by what it is, its brand or colour: black earbuds, blue bottle…",
            max_chars=300,
            icon=":material/search:",
            label_visibility="collapsed",
        )
    with st.container(key="fbpanel-filters"):
        first, second, third, fourth = st.columns([1.3, 1.2, 1, 1.2], gap="medium")
        kind = first.segmented_control("Type", list(TYPE_CHOICES), default="All", key="browse-type")
        category = second.selectbox("Category", list(CATEGORY_CHOICES))
        status = third.selectbox("Status", list(STATUS_CHOICES))
        area = fourth.text_input("Campus area", placeholder="e.g. Library", max_chars=100)
    try:
        return ItemSearchFilters(
            query_text=query,
            type=TYPE_CHOICES[kind or "All"],
            category=CATEGORY_CHOICES[category],
            status=STATUS_CHOICES[status],
            campus_area=area,
        )
    except ValueError:
        st.warning("These filters are not valid.")
        return None


def render() -> None:
    page_header("Browse items", "Search every lost and found report on campus.", icons.SEARCH)
    filters = filters_from_form()
    if filters is None:
        return
    try:
        with open_api() as api:
            items = api.list_items(filters)
    except ApiError as error:
        st.error(error_text(error))
        return
    st.caption(f"{len(items)} item(s) found")
    if not items:
        empty_state(
            "No matching items",
            "Nothing matches these filters. Try fewer words or another category.",
            icons.SEARCH,
        )
        return
    chosen = item_grid(items, key="browse")
    if chosen is not None:
        routes.go(routes.ITEM, chosen)
