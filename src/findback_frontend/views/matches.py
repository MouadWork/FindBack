"""Possible matches. Nothing here is invented, and each method keeps its own label.

* **Compare details (no AI)**: ``GET /items/{id}/matches/simple``, the server's
  deterministic comparison of public details (architecture section 8.5, B1).
* **AI check**: ``POST /items/{id}/matches``, the hybrid: the same comparison picks the
  candidates and an AI rates each one; only those it finds likely are shown, with the
  comparison's own details as the explanation. When no AI answers the backend says
  ``matching_unavailable`` and this page says so plainly; it never shows the simple
  comparison in its place.

Cloud consent covers one AI check only, as in smart search: the box is unticked again as
soon as the check has been sent, whatever its answer.
"""

from html import escape

import streamlit as st

from findback_contracts.ai import INFERENCE_BADGE_LABELS
from findback_contracts.enums import ItemStatus, ItemType
from findback_contracts.items import ItemPublic
from findback_contracts.matches import (
    LIKELIHOOD_MAX,
    MatchResponse,
    SimpleMatch,
    SimpleMatchResponse,
)
from findback_contracts.search import ItemSearchFilters
from findback_frontend import routes
from findback_frontend.api_client import ApiError
from findback_frontend.presentation import TYPE_LABELS, error_text, simple_match_lines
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
SIMPLE_MATCH_LABEL = "Simple attribute match (no AI)"
SIMPLE_MATCH_NOTE = (
    "Counts the public details both posts share: category, words, colour, campus area, "
    "date and detected objects. It can miss a match and list an unrelated post, so "
    "check the post yourself."
)
AI_LABEL = "AI check of the compared posts"
AI_NOTE = (
    "The comparison above picks the candidates; an AI then rates how likely each one is "
    "the same object, and only the likely ones are shown. The AI adds no text of its own: "
    "the details listed are the server's comparison."
)
AI_UNAVAILABLE = (
    "The AI check is unavailable on this server right now. No result is guessed or invented."
)
CONSENT_LABEL = "Allow cloud AI help for this check"
CONSENT_HELP = (
    "Only the two posts' public details (title, category, colour, description, campus "
    "area, date) are sent to the cloud AI (Google Gemini), and only for this check. "
    "Without this box nothing leaves the FindBack server."
)


def consent_key(item_id: str) -> str:
    return f"match-cloud-consent-{item_id}"


def run_ai_check(item_id: str) -> None:
    """The AI button's callback: read the consent, withdraw it, then ask the server.

    A callback runs before the page is drawn again, so it may untick the box. The consent
    is withdrawn before the request, whatever its answer.
    """
    key = consent_key(item_id)
    consent = st.session_state.get(key) is True
    st.session_state[key] = False
    try:
        with open_api() as api:
            st.session_state[f"matches-{item_id}"] = api.rank_matches(
                item_id, cloud_consent=consent
            )
    except ApiError as failure:
        st.session_state[f"matches-{item_id}"] = failure


def show_matches(item_id: str) -> None:
    """Both methods run on request; each answer is kept so its buttons keep working."""
    sub_heading("⇄", "Possible matches", "Open posts of the opposite type, compared on request.")
    simple_state, ai_state = f"simple-matches-{item_id}", f"matches-{item_id}"
    buttons = st.columns(2, gap="small")
    if buttons[0].button(
        "Compare details (no AI)",
        key=f"simple-{item_id}",
        type="primary",
        icon=":material/rule:",
        width="stretch",
    ):
        try:
            with open_api() as api:
                st.session_state[simple_state] = api.simple_matches(item_id)
        except ApiError as failure:
            st.session_state[simple_state] = failure
    buttons[1].button(
        "Find possible matches",
        key=f"match-{item_id}",
        icon=":material/compare_arrows:",
        width="stretch",
        help="The comparison, checked by an AI on the server when one is switched on.",
        on_click=run_ai_check,
        args=(item_id,),
    )
    st.checkbox(CONSENT_LABEL, key=consent_key(item_id), help=CONSENT_HELP)
    simple, ranked = st.session_state.get(simple_state), st.session_state.get(ai_state)
    if simple is None and ranked is None:
        st.caption(
            "Compares open posts of the opposite type. Nothing runs until you ask; "
            "the comparison without AI always works."
        )
        return
    if simple is not None:
        _show_simple(item_id, simple)
    if ranked is not None:
        _show_ranked(item_id, ranked)


def _show_simple(item_id: str, result: SimpleMatchResponse | ApiError) -> None:
    st.markdown(f"##### {SIMPLE_MATCH_LABEL}")
    if isinstance(result, ApiError):
        st.error(error_text(result))
        return
    st.caption(SIMPLE_MATCH_NOTE)
    if not result.matches:
        note("No open post of the opposite type shares enough details yet.")
        return
    for match in result.matches:
        agrees, differs = simple_match_lines(match)
        with st.container(key=f"fbmatch-simple-{item_id}-{match.item_id}"):
            st.html(f'<div class="fb-fact">{escape(match.title)}</div>')
            st.markdown(f"**{len(agrees)} matching details**")
            st.text("\n".join(f"✓ {line}" for line in agrees))
            if differs:
                st.caption("Differences:")
                st.text("\n".join(f"✗ {line}" for line in differs))
            if st.button("Open this item", key=f"open-simple-{item_id}-{match.item_id}"):
                routes.go(routes.ITEM, match.item_id)


def _show_ranked(item_id: str, result: MatchResponse | ApiError) -> None:
    st.markdown(f"##### {AI_LABEL}")
    if isinstance(result, ApiError):
        if result.code == "matching_unavailable":
            st.warning(AI_UNAVAILABLE)
            note(
                "Use \u201cCompare details (no AI)\u201d above, or browse the open posts by "
                "category and campus area: both run on the server without any AI.",
                icons.SEARCH,
            )
        else:
            st.error(error_text(result))
        return
    if not result.matches:
        note("No open post of the opposite type looks like the same object.")
        return
    st.caption(AI_NOTE)
    if result.model:
        st.caption(f"Rated by {result.model}")
    if result.source is not None:
        st.caption(
            f"{INFERENCE_BADGE_LABELS[result.source]}. AI suggestions can be wrong: "
            "check every detail yourself."
        )
    for match in result.matches:
        with st.container(key=f"fbmatch-{item_id}-{match.item_id}"):
            st.markdown(f"**{TIER_LABELS.get(match.tier.value, match.tier.value)}**")
            if match.details is not None:
                _show_details(match.details, match.likelihood)
            if match.reason:
                st.text(match.reason)
            if match.differences:
                st.caption("Differences:")
                st.text(match.differences)
            if st.button("Open this item", key=f"open-{item_id}-{match.item_id}"):
                routes.go(routes.ITEM, match.item_id)


def _show_details(details: SimpleMatch, likelihood: int | None) -> None:
    st.html(f'<div class="fb-fact">{escape(details.title)}</div>')
    if likelihood is not None:
        st.caption(f"AI rating: {likelihood} out of {LIKELIHOOD_MAX}")
    agrees, differs = simple_match_lines(details)
    st.text("\n".join(f"✓ {line}" for line in agrees))
    if differs:
        st.caption("Differences:")
        st.text("\n".join(f"✗ {line}" for line in differs))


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
        "Two ways to compare",
        "\u201cCompare details (no AI)\u201d always works: the server lists exactly which "
        "public details two posts share. \u201cFind possible matches\u201d has an AI on "
        "the server check those candidates when one is switched on, and says plainly "
        "when none is. Neither guesses or invents a match.",
        "AI optional",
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
            "Private details and claim answers are never sent to an AI provider; "
            "the cloud AI is used only when you tick the box for one check.",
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
