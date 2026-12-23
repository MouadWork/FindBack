"""Browse: filters are sent to ``GET /items``; the backend does the searching.

Smart search (``POST /search/intent``) turns the search text into filters. Without the
user's consent the text never leaves the FindBack server: the server's local AI or its
keyword parser reads it. The consent is a box for one search, or, where only the cloud AI
is available, the button itself, which says so (``ui.ai_help``). Arabic script without
consent is refused by the server (``409 consent_required``), and the page says how to go on.
The filters it finds are put into the filter controls, where the user can still change them.

Consent covers one search only: the box is unticked again as soon as a smart search has
been sent, whatever its answer, so the next search stays on the server unless the user
ticks it again.
"""

from dataclasses import dataclass
from typing import Literal

import streamlit as st

from findback_contracts.enums import ItemCategory, ItemStatus, ItemType
from findback_contracts.errors import ErrorCode
from findback_contracts.limits import SEARCH_QUERY_MAX
from findback_contracts.search import ItemSearchFilters, SearchIntentResponse
from findback_frontend import routes
from findback_frontend.api_client import ApiError
from findback_frontend.presentation import (
    CATEGORY_LABELS,
    CONSENT_REQUIRED_TEXT,
    error_text,
    smart_search_caption,
)
from findback_frontend.session import open_api
from findback_frontend.ui import icons
from findback_frontend.ui.ai_help import GEMINI_TERMS, LIMIT_TEXT, AiHelp, ai_help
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
TYPE_LABELS = {value: label for label, value in TYPE_CHOICES.items()}
QUERY_KEY = "browse-query"
TYPE_KEY = "browse-type"
CATEGORY_KEY = "browse-category"
AREA_KEY = "browse-area"
STATUS_KEY = "browse-status"
CONSENT_KEY = "browse-cloud-consent"
SMART_STATE = "browse-smart"  # the last SmartSearch, kept while its text is unchanged
NOTICE_STATE = "browse-smart-notice"  # (kind, text) to show once after a smart search
SMART_LABEL = "Smart search"
CONSENT_LABEL = "Allow cloud AI help for this search"
CONSENT_HELP = (
    "Only your search text is sent to the cloud AI (Google Gemini), and only for this "
    "search. Without this box the text never leaves the FindBack server. Needed for "
    "searches in Arabic script."
)
SEARCH_CLOUD = "Smart search sends this text, and nothing else, to Google Gemini. " + GEMINI_TERMS
SEARCH_BASIC = (
    "Smart search reads your words with fixed rules on this site: no AI, nothing is sent elsewhere."
)
NO_CLOUD_FOR_ARABIC = (
    "Smart search needs the cloud AI to read Arabic script, and it is not available right now. "
    "Showing posts that contain your words instead."
)
UNAVAILABLE_PREFIX = "Smart search could not run:"
FALLBACK_SUFFIX = "Showing results for your words instead."


@dataclass(frozen=True)
class SmartSearch:
    query: str
    intent: SearchIntentResponse


def run_smart_search() -> None:
    """The Smart search button's callback: read the text, then withdraw the consent.

    A callback runs before the page is drawn again, so it may still untick the consent
    box and set the filter controls. The consent is withdrawn in every case, success
    or failure, before anything else can happen.
    """
    query = str(st.session_state.get(QUERY_KEY, "")).strip()
    st.session_state.pop(NOTICE_STATE, None)
    consent = st.session_state.get(CONSENT_KEY) is True
    st.session_state[CONSENT_KEY] = False
    if not query:
        return
    help_ = AiHelp.CHOICE
    try:
        with open_api() as api:
            help_ = ai_help(api)
            consent = consent or help_ is AiHelp.CLOUD
            intent = api.search_intent(query, cloud_consent=consent)
    except ApiError as error:
        st.session_state.pop(SMART_STATE, None)
        if error.code == ErrorCode.CONSENT_REQUIRED and help_ is AiHelp.CHOICE:
            st.session_state[NOTICE_STATE] = ("warning", CONSENT_REQUIRED_TEXT)
        elif error.code == ErrorCode.CONSENT_REQUIRED:  # there is no consent box to tick
            st.session_state[NOTICE_STATE] = ("info", NO_CLOUD_FOR_ARABIC)
        else:
            text = f"{UNAVAILABLE_PREFIX} {error_text(error)} {FALLBACK_SUFFIX}"
            st.session_state[NOTICE_STATE] = ("info", text)
        return
    st.session_state[SMART_STATE] = SmartSearch(query, intent)
    if intent.type is not None:
        st.session_state[TYPE_KEY] = TYPE_LABELS[intent.type]
    if intent.category is not None:
        st.session_state[CATEGORY_KEY] = CATEGORY_LABELS[intent.category]
    if intent.campus_area:
        st.session_state[AREA_KEY] = intent.campus_area


def current_smart_search(query: str) -> SmartSearch | None:
    """The smart search for this exact text; a changed text forgets it."""
    smart = st.session_state.get(SMART_STATE)
    if isinstance(smart, SmartSearch) and smart.query == query:
        return smart
    st.session_state.pop(SMART_STATE, None)
    return None


def clear_filters() -> None:
    """Back to the default search: every open item, no text and no smart search."""
    st.session_state[QUERY_KEY] = ""
    st.session_state[TYPE_KEY] = "All"
    st.session_state[CATEGORY_KEY] = next(iter(CATEGORY_CHOICES))
    st.session_state[STATUS_KEY] = next(iter(STATUS_CHOICES))
    st.session_state[AREA_KEY] = ""
    st.session_state.pop(SMART_STATE, None)


def filters_from_form(help_: AiHelp) -> ItemSearchFilters | None:
    st.session_state.setdefault(TYPE_KEY, "All")
    with st.container(key="fb-search"):
        query = st.text_input(
            "Search",
            placeholder="Search by what it is, its brand or colour: black earbuds, blue bottle…",
            max_chars=SEARCH_QUERY_MAX,
            icon=":material/search:",
            label_visibility="collapsed",
            key=QUERY_KEY,
        ).strip()
        consent_column, smart_column = st.columns([3, 1], vertical_alignment="center")
        if help_ is AiHelp.CHOICE:
            consent_column.checkbox(CONSENT_LABEL, key=CONSENT_KEY, help=CONSENT_HELP)
        elif help_ is not AiHelp.SERVER:
            consent_column.caption(
                {AiHelp.CLOUD: SEARCH_CLOUD, AiHelp.LIMIT: LIMIT_TEXT}.get(help_, SEARCH_BASIC)
            )
        smart_column.button(
            SMART_LABEL,
            icon=":material/auto_awesome:",
            disabled=not query,
            width="stretch",
            on_click=run_smart_search,
        )
    notice = st.session_state.pop(NOTICE_STATE, None)
    if isinstance(notice, tuple) and notice[0] == "warning":
        st.warning(notice[1])
    elif isinstance(notice, tuple):
        st.info(notice[1])
    smart = current_smart_search(query)
    with st.container(key="fbpanel-filters"):
        first, second, third, fourth = st.columns([1.3, 1.2, 1, 1.2], gap="medium")
        kind = first.segmented_control("Type", list(TYPE_CHOICES), key=TYPE_KEY)
        category = second.selectbox("Category", list(CATEGORY_CHOICES), key=CATEGORY_KEY)
        status = third.selectbox("Status", list(STATUS_CHOICES), key=STATUS_KEY)
        area = fourth.text_input(
            "Location", placeholder="e.g. City park", max_chars=100, key=AREA_KEY
        )
    if smart is not None:
        st.text(smart_search_caption(smart.intent))  # plain text: never markup
    try:
        return ItemSearchFilters(
            query_text=query,
            keywords=list(smart.intent.keywords) if smart else [],
            type=TYPE_CHOICES[kind or "All"],
            category=CATEGORY_CHOICES[category],
            color=(smart.intent.color or "") if smart else "",
            status=STATUS_CHOICES[status],
            campus_area=area,
        )
    except ValueError:
        st.warning("These filters are not valid.")
        return None


def render() -> None:
    page_header(
        "Browse items",
        "Search every lost and found report.",
        icons.SEARCH,
        ("Discover", "Browse"),
    )
    with open_api() as api:
        help_ = ai_help(api)
    filters = filters_from_form(help_)
    if filters is None:
        return
    try:
        with open_api() as api:
            items = api.list_items(filters)
    except ApiError as error:
        st.error(error_text(error))
        return
    count, reset = st.columns([4, 1], vertical_alignment="center")
    count.caption(f"{len(items)} item(s) found")
    reset.button(
        "Clear filters",
        icon=":material/filter_alt_off:",
        type="tertiary",
        on_click=clear_filters,
        key="browse-clear",
    )
    if not items:
        if empty_state(
            "No matching items",
            "Nothing matches these filters. Try fewer words, another category, or report "
            "what you lost so finders can reach you.",
            icons.SEARCH,
            action="Report a lost or found item",
            key="browse-report",
        ):
            routes.go(routes.REPORT)
        return
    chosen = item_grid(items, key="browse")
    if chosen is not None:
        routes.go(routes.ITEM, chosen)
