"""Dashboard: real counts and the newest posts, straight from ``GET /items``.

A signed-in user also sees their own activity: open posts, claims waiting for their
decision, accepted claims and unread notifications. Every number comes from the API.
"""

from dataclasses import dataclass

import streamlit as st

from findback_contracts.enums import ClaimStatus, ItemStatus, ItemType
from findback_contracts.search import ItemSearchFilters
from findback_frontend import routes
from findback_frontend.api_client import ApiError, FindBackApi
from findback_frontend.presentation import error_text, stats_of
from findback_frontend.session import open_api
from findback_frontend.ui import icons
from findback_frontend.ui.components import empty_state, hero, item_grid, section, stat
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


def activity_panel(activity: Activity) -> None:
    section(ACTIVITY_TITLE, "Your own posts, claims and messages.")
    columns = st.columns(4, gap="medium")
    with columns[0]:
        stat("My open posts", activity.open_posts, icons.TAG, "navy", "Still active")
        if st.button("Manage posts", key="dash-posts", width="stretch"):
            routes.go(routes.MY_POSTS)
    with columns[1]:
        stat("Claims to decide", activity.to_decide, icons.HELP, "amber", "On items you found")
        if st.button("Review claims", key="dash-claims", width="stretch"):
            routes.go(routes.CLAIMS)
    with columns[2]:
        stat("Accepted claims", activity.accepted, icons.CHECK, "green", "Arrange the hand-over")
        if st.button("Open chats", key="dash-chats", width="stretch"):
            routes.go(routes.CHATS)
    with columns[3]:
        stat("Unread notifications", activity.unread, icons.BELL, "blue", "Claims and messages")
        if st.button("See notifications", key="dash-notes", width="stretch"):
            routes.go(routes.NOTIFICATIONS)


QUICK_ACTIONS: tuple[tuple[str, str, str], ...] = (
    ("lost", "Report lost item", ":material/help:"),
    ("found", "Report found item", ":material/volunteer_activism:"),
    ("search", "Search items", ":material/search:"),
    ("posts", "My posts", ":material/inventory_2:"),
    ("notes", "Notifications", ":material/notifications:"),
)


def quick_bar() -> None:
    """One row of large shortcuts to the main tasks (wraps on small screens)."""
    with st.container(key="fbquick"):
        columns = st.columns(len(QUICK_ACTIONS), gap="small")
        for column, (name, label, icon) in zip(columns, QUICK_ACTIONS, strict=True):
            if column.button(label, key=f"quick-{name}", icon=icon, width="stretch"):
                if name == "lost":
                    report.start_report(ItemType.LOST)
                elif name == "found":
                    report.start_report(ItemType.FOUND)
                else:
                    routes.go(
                        {"search": routes.BROWSE, "posts": routes.MY_POSTS}.get(
                            name, routes.NOTIFICATIONS
                        )
                    )


def quick_actions() -> None:
    with st.container(key="fbpanel-actions"):
        st.html(
            '<div class="fb-sub"><div class="num">→</div><div><h4>Get started</h4>'
            "<p>Lost something, or holding something that isn't yours?</p></div></div>"
        )
        if st.button(
            "Report a lost or found item",
            icon=":material/add_circle:",
            type="primary",
            width="stretch",
        ):
            routes.go(routes.REPORT)
        if st.button("Browse all items", icon=":material/search:", width="stretch"):
            routes.go(routes.BROWSE)
        st.caption("Reporting takes about a minute. Photos are checked and blurred first.")


def render() -> None:
    banner, actions = st.columns([2.3, 1], gap="medium")
    with banner:
        hero(
            "Lost it on campus? Let's get it back.",
            "FindBack connects people who lost something with the people who found it, "
            "with privacy built in from the first photo.",
            eyebrow="University lost & found",
            steps=("Report the item", "Browse open posts", "Get it back"),
        )
    with actions:
        quick_actions()
    quick_bar()

    try:
        with open_api() as api:
            items = api.list_items(ItemSearchFilters(status="all"))
            activity = activity_of(api)
    except ApiError as error:
        st.error(error_text(error))
        return
    if activity is not None:
        activity_panel(activity)

    stats = stats_of(items)
    section("Campus at a glance", "Live counts from the FindBack API.")
    columns = st.columns(4, gap="medium")
    with columns[0]:
        stat("Open lost reports", stats.lost_open, icons.HELP, "red", "Still missing")
    with columns[1]:
        stat("Open found reports", stats.found_open, icons.BOX, "green", "Waiting for owner")
    with columns[2]:
        stat("Returned to owner", stats.returned, icons.RETURN, "blue", "Back with owner")
    with columns[3]:
        stat("All posts", stats.total, icons.TAG, "navy", "Lost and found")
    if stats.capped:
        st.caption("The API lists the newest 100 posts, so these counts cover those.")

    section("Recently posted", "The newest lost and found reports on campus.")
    if not items:
        empty_state(
            "Nothing here yet",
            "No items have been posted yet. Be the first: report a lost or found item.",
        )
        return
    chosen = item_grid(items[:RECENT_COUNT], key="recent")
    if chosen is not None:
        routes.go(routes.ITEM, chosen)
