"""Home: a landing page for guests, a personal dashboard once signed in.

Both start with the three things people come for (I lost something, I found something,
search) and end with real counts and the newest posts, straight from ``GET /items``. Guests
also read how FindBack works; a signed-in user sees their own activity instead: open posts,
claims waiting for their decision, accepted claims and unread notifications. Every number
comes from the API; only the example in the landing banner is drawn, and it says so.
"""

from dataclasses import dataclass

import streamlit as st

from findback_contracts.enums import ClaimStatus, ItemStatus, ItemType
from findback_contracts.items import ItemPublic
from findback_contracts.search import ItemSearchFilters
from findback_frontend import routes
from findback_frontend.api_client import ApiError, FindBackApi
from findback_frontend.config import REGISTER_LABEL, SIGN_IN_LABEL
from findback_frontend.presentation import Stats, error_text, stats_of
from findback_frontend.session import ACCOUNT_NAME_STATE, config, open_api
from findback_frontend.ui import icons
from findback_frontend.ui.components import (
    DEMO_MARKER,
    action_card,
    auth_anchor,
    empty_state,
    flow,
    hero,
    item_grid,
    match_art,
    register_button,
    section,
    stat,
    tile,
)
from findback_frontend.views import report

RECENT_COUNT = 6
ACTIVITY_TITLE = "Your activity"


@dataclass(frozen=True)
class Activity:
    open_posts: int
    to_decide: int
    accepted: int
    unread: int


def activity_of(api: FindBackApi) -> Activity | None:
    """The signed-in user's own numbers, or None for a guest or when they cannot load."""
    if not api.signed_in:
        return None
    try:
        posts = api.my_items()
        received = api.claims_received()
        mine = api.my_claims()
        unread = api.unread_count()
    except ApiError:
        return None
    return Activity(
        open_posts=sum(1 for item in posts if item.status is ItemStatus.ACTIVE),
        to_decide=sum(1 for claim in received if claim.status is ClaimStatus.PENDING),
        accepted=sum(1 for claim in mine if claim.status is ClaimStatus.ACCEPTED),
        unread=unread,
    )


HOW_IT_WORKS = (
    (
        icons.TAG,
        "Report it",
        "Say what you lost or found, where and when. A photo is optional.",
    ),
    (
        icons.EYE_OFF,
        "Protect the photo",
        "Pick your object and blur anything private. Nothing is published before you approve it.",
    ),
    (
        icons.LINK,
        "See possible matches",
        "Your report is compared with the opposite kind. You decide which ones fit.",
    ),
    (
        icons.CHECK,
        "Prove it, get it back",
        "The owner answers the finder's questions, then you arrange the hand-over in a chat.",
    ),
)
TRUST = (
    (
        icons.IMAGE,
        "Your original photo is never stored",
        "Only the small picture you approved, with your blurred areas, is published.",
    ),
    (
        icons.LOCK,
        "Private details stay private",
        "Details only the owner knows are used to check claims and never shown publicly.",
    ),
    (
        icons.SHIELD,
        "People decide, not the AI",
        "AI and object detection only suggest. The finder decides on every claim.",
    ),
)
HERO_POINTS = ("Free to use", "Nothing to install", "Your email is never shown")


def guest_hero() -> None:
    settings = config()
    hero(
        "Lost something? Let's get it back.",
        "FindBack connects people who lost something with the people who found it, with "
        "privacy built in from the first photo.",
        "Lost & found, anywhere",
        actions=(
            auth_anchor(REGISTER_LABEL, settings.register_url, icon=icons.USER),
            auth_anchor(SIGN_IN_LABEL, settings.sign_in_url, icon=icons.LOGIN, primary=False),
        ),
        art=match_art(),
        points=HERO_POINTS,
    )


def member_hero() -> None:
    name = st.session_state.get(ACCOUNT_NAME_STATE)
    words = name.removeprefix(DEMO_MARKER).split() if isinstance(name, str) else []
    first = words[0] if words else ""
    hero(
        f"Welcome back, {first}" if first else "Welcome back",
        "What happened? Report it in about a minute, or look through the open posts.",
        "Your dashboard",
    )


def quick_actions() -> None:
    """The three things people come for."""
    with st.container(key="fbactions"):
        lost, found, search = st.columns(3, gap="medium")
        with lost:
            if action_card(
                "lost",
                "red",
                icons.HELP,
                "I lost something",
                "Describe it so that whoever finds it can reach you.",
                "Report a lost item",
                primary=True,
            ):
                report.start_report(ItemType.LOST)
        with found:
            if action_card(
                "found",
                "green",
                icons.BOX,
                "I found something",
                "Post it safely and let the owner prove it is theirs.",
                "Report a found item",
                primary=True,
            ):
                report.start_report(ItemType.FOUND)
        with search:
            if action_card(
                "search",
                "blue",
                icons.SEARCH,
                "I want to look around",
                "Search every open post by words, category or place.",
                "Browse all items",
            ):
                routes.go(routes.BROWSE)


def activity_panel(activity: Activity) -> None:
    section(ACTIVITY_TITLE, "Your own posts, claims and messages.")
    cards = (
        ("My open posts", activity.open_posts, icons.TAG, "navy", "Still active"),
        ("Claims to decide", activity.to_decide, icons.HELP, "amber", "On items you found"),
        ("Accepted claims", activity.accepted, icons.CHECK, "green", "Arrange the hand-over"),
        ("Unread notifications", activity.unread, icons.BELL, "blue", "Claims and messages"),
    )
    buttons = (
        ("Manage posts", "dash-posts", routes.MY_POSTS),
        ("Review claims", "dash-claims", routes.CLAIMS),
        ("Open chats", "dash-chats", routes.CHATS),
        ("See notifications", "dash-notes", routes.NOTIFICATIONS),
    )
    with st.container(key="fbstats-mine"):
        columns = st.columns(4, gap="medium")
        for column, card, (label, key, page) in zip(columns, cards, buttons, strict=True):
            with column:
                stat(*card)
                if st.button(label, key=key, width="stretch"):
                    routes.go(page)


def counts_panel(stats: Stats) -> None:
    section("FindBack at a glance", "Live counts of the posts on FindBack.")
    cards = (
        ("Open lost reports", stats.lost_open, icons.HELP, "red", "Still missing"),
        ("Open found reports", stats.found_open, icons.BOX, "green", "Waiting for owner"),
        ("Returned to owner", stats.returned, icons.RETURN, "blue", "Back with owner"),
        ("All posts", stats.total, icons.TAG, "navy", "Lost and found"),
    )
    with st.container(key="fbstats-all"):
        for column, card in zip(st.columns(4, gap="medium"), cards, strict=True):
            with column:
                stat(*card)
    if stats.capped:
        st.caption("Only the newest 100 posts are listed, so these counts cover those.")


def how_it_works() -> None:
    section("How it works", "Four steps from lost to back in your hands.")
    flow(HOW_IT_WORKS)


def trust_panel() -> None:
    section("Safe by design", "What you share, and with whom, stays your decision.")
    with st.container(key="fbtiles-trust"):
        for column, (icon, title, text) in zip(st.columns(3, gap="medium"), TRUST, strict=True):
            column.html(tile(icon, title, text))
    with st.container(key="fbcta", horizontal_alignment="center"):
        st.html(
            "<h3>Ready when you are</h3>"
            "<p>An account takes less than a minute. You can browse without one.</p>"
        )
        register_button()


def recent_panel(items: list[ItemPublic]) -> None:
    section("Recently posted", "The newest lost and found reports.")
    if not items:
        empty_state(
            "Nothing here yet",
            "No items have been posted yet. Be the first: report a lost or found item.",
        )
        return
    chosen = item_grid(items[:RECENT_COUNT], key="recent")
    if chosen is not None:
        routes.go(routes.ITEM, chosen)


def render() -> None:
    with open_api() as api:
        signed_in = api.signed_in
        if signed_in:
            member_hero()
        else:
            guest_hero()
        quick_actions()
        try:
            items = api.list_items(ItemSearchFilters(status="all"))
        except ApiError as error:
            st.error(error_text(error))
            return
        activity = activity_of(api)
    if activity is not None:
        activity_panel(activity)
    if not signed_in:
        how_it_works()
    recent_panel(items)
    counts_panel(stats_of(items))
    if not signed_in:
        trust_panel()
