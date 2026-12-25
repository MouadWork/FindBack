"""FindBack's Streamlit entry point: ``streamlit run src/findback_frontend/streamlit_app.py``."""

from html import escape

import streamlit as st

from findback_frontend import routes
from findback_frontend.api_client import ApiError
from findback_frontend.presentation import error_text
from findback_frontend.session import (
    ACCOUNT_NAME_STATE,
    config,
    forget_refusal,
    open_api,
    session_refused,
)
from findback_frontend.ui import icons
from findback_frontend.ui.components import (
    DEMO_MARKER,
    footer,
    leave_for,
    register_button,
    sign_in_button,
)
from findback_frontend.ui.theme import apply_theme
from findback_frontend.views.notifications import BADGE_SECONDS, sidebar_badge

# The sidebar's navigation groups, in order. Notifications sit with the account box,
# where their unread count refreshes on its own.
NAV_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Discover", (routes.DASHBOARD, routes.BROWSE, routes.MATCHES)),
    ("My activity", (routes.REPORT, routes.MY_POSTS, routes.CLAIMS, routes.CHATS)),
    ("Trust & safety", (routes.PRIVACY,)),
)
# Diagnostics is a developer page: it is never in the menu. On a dev/test backend it is
# still reachable by its address (/diagnostics); a production app has no such page (D9).
SIDEBAR_PAGES = tuple(name for _, names in NAV_GROUPS for name in names)
LOGOUT_TICKET_STATE = "logout-ticket"
SESSION_ENDED = "Your sign-in has ended. Please sign in again."
SIGNING_OUT = "Signing you out…"
SERVER_OFFLINE = "Server unreachable"  # users see this in production too: no developer jargon
# Streamlit marks the current page link only with a generated class, so the theme finds it
# through this container key instead.
CURRENT_NAV_KEY = "fb-nav-current"


BRAND = (
    f'<div class="fb-brand"><div class="fb-logo">{icons.SEARCH}</div><div>'
    '<div class="name">FindBack</div><div class="tag">Lost &amp; found, everywhere</div>'
    "</div></div>"
)


def side_label(text: str) -> None:
    st.html(f'<div class="fb-side-label">{escape(text)}</div>')


def account_box() -> None:
    st.html('<div class="fb-side-rule"></div>')
    side_label("Account")
    forget_refusal()
    ticket = st.session_state.get(LOGOUT_TICKET_STATE)
    if isinstance(ticket, str):
        # The server has ended the session; only it can clear the HttpOnly cookie, on its own
        # page, which comes straight back here as a guest (sign in, create an account).
        session_refused()
        st.caption(SIGNING_OUT)
        leave_for("Continue", config().logout_complete_url(ticket), icon=icons.LOGOUT)
        return
    with open_api() as api:
        if not api.healthy():
            st.error(SERVER_OFFLINE)
            return
        if not api.signed_in:
            st.caption("Browsing as a guest")
            sign_in_button(width="stretch")
            register_button(width="stretch")
            return
        try:
            me = api.me()
        except ApiError as error:
            ended = error.code == "unauthenticated"
            if ended:
                session_refused()  # this box runs before the page, which is then a guest's
            st.caption(SESSION_ENDED if ended else error_text(error))
            sign_in_button(width="stretch")
            if ended:
                register_button(width="stretch")
            return
        st.session_state[ACCOUNT_NAME_STATE] = me.display_name
        initial = escape(me.display_name.removeprefix(DEMO_MARKER).strip()[:1].upper() or "?")
        st.html(
            f'<div class="fb-me"><div class="fb-avatar">{initial}</div><div>'
            f"<small>Signed in as</small><b>{escape(me.display_name)}</b></div></div>"
        )
        st.fragment(sidebar_badge, run_every=BADGE_SECONDS)()
        if st.button("Sign out", icon=":material/logout:", width="stretch"):
            try:
                st.session_state[LOGOUT_TICKET_STATE] = api.logout()
            except ApiError as error:
                st.caption(error_text(error))
            else:
                st.rerun()


def main() -> None:
    st.set_page_config(page_title="FindBack", page_icon="🔎", layout="wide")
    apply_theme()
    pages = routes.pages()
    navigation = st.navigation(list(pages.values()), position="hidden")
    with st.sidebar:
        st.html(BRAND)
        for group, names in NAV_GROUPS:
            present = [name for name in names if name in pages]  # no Diagnostics in prod
            if present:
                side_label(group)
            for name in present:
                if pages[name] is navigation:  # st.navigation returns the page it runs
                    with st.container(key=CURRENT_NAV_KEY):
                        st.page_link(pages[name])
                else:
                    st.page_link(pages[name])
        account_box()
    if st.query_params.get("signin") == "failed":
        st.error("Sign-in failed. Please try again.")
    if st.query_params.get("signout") == "failed":
        st.error("Sign-out could not be completed. Please try again.")
    navigation.run()
    footer()


main()
