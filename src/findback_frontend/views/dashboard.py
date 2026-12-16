"""Dashboard: real counts and the newest posts, straight from ``GET /items``."""

import streamlit as st

from findback_contracts.search import ItemSearchFilters
from findback_frontend import routes
from findback_frontend.api_client import ApiError
from findback_frontend.presentation import error_text, stats_of
from findback_frontend.session import open_api
from findback_frontend.ui import icons
from findback_frontend.ui.components import empty_state, hero, item_grid, section, stat

RECENT_COUNT = 6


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

    try:
        with open_api() as api:
            items = api.list_items(ItemSearchFilters(status="all"))
    except ApiError as error:
        st.error(error_text(error))
        return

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
