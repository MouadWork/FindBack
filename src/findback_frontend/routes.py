"""The app's pages, built once per run and shared by the views for navigation."""

from typing import Final

import streamlit as st
from streamlit.navigation.page import StreamlitPage

from findback_frontend.session import config
from findback_frontend.views import (
    browse,
    chats,
    claims,
    dashboard,
    diagnostics,
    item_detail,
    matches,
    my_posts,
    notifications,
    privacy,
    report,
)

DASHBOARD: Final = "dashboard"
BROWSE: Final = "browse"
REPORT: Final = "report"
ITEM: Final = "item"
MATCHES: Final = "matches"
PRIVACY: Final = "privacy"
CLAIMS: Final = "claims"
MY_POSTS: Final = "my-posts"
CHATS: Final = "chats"
NOTIFICATIONS: Final = "notifications"
DIAGNOSTICS: Final = "diagnostics"  # dev/test backends only (D9); the page says so
ITEM_QUERY: Final = "id"


def pages() -> dict[str, StreamlitPage]:
    """Every page of this environment: Diagnostics does not exist in production."""
    every = {
        DASHBOARD: st.Page(
            dashboard.render,
            title="Dashboard",
            icon=":material/space_dashboard:",
            url_path=DASHBOARD,
            default=True,
        ),
        BROWSE: st.Page(
            browse.render, title="Browse items", icon=":material/search:", url_path=BROWSE
        ),
        REPORT: st.Page(
            report.render, title="Report an item", icon=":material/add_circle:", url_path=REPORT
        ),
        MY_POSTS: st.Page(
            my_posts.render,
            title="My posts",
            icon=":material/inventory_2:",
            url_path=MY_POSTS,
        ),
        CLAIMS: st.Page(
            claims.render, title="Claims", icon=":material/handshake:", url_path=CLAIMS
        ),
        CHATS: st.Page(chats.render, title="Chats", icon=":material/forum:", url_path=CHATS),
        NOTIFICATIONS: st.Page(
            notifications.render,
            title="Notifications",
            icon=":material/notifications:",
            url_path=NOTIFICATIONS,
        ),
        MATCHES: st.Page(
            matches.render, title="Matches", icon=":material/compare_arrows:", url_path=MATCHES
        ),
        PRIVACY: st.Page(
            privacy.render, title="Privacy & AI", icon=":material/verified_user:", url_path=PRIVACY
        ),
        DIAGNOSTICS: st.Page(
            diagnostics.render,
            title="Diagnostics",
            icon=":material/monitor_heart:",
            url_path=DIAGNOSTICS,
        ),
        ITEM: st.Page(
            item_detail.render, title="Item details", icon=":material/description:", url_path=ITEM
        ),
    }
    if not config().dev_tools:
        del every[DIAGNOSTICS]
    return every


def go(page: str, item_id: str | None = None) -> None:
    target = pages()[page]
    st.switch_page(target, query_params={ITEM_QUERY: item_id} if item_id else None)
