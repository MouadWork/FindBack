"""Notifications (``/notifications``): what happened to my claims, items and chats.

A notification only says what kind of event happened and on which item. Opening it
marks it read and goes to the related claim list or chat, where the backend decides
again what may be shown.
"""

from typing import Final

import streamlit as st

from findback_contracts.enums import NotificationType
from findback_contracts.notifications import NotificationView
from findback_frontend import routes
from findback_frontend.api_client import ApiError, FindBackApi
from findback_frontend.presentation import error_text, notification_text, posted_on
from findback_frontend.session import open_api
from findback_frontend.ui import icons
from findback_frontend.ui.components import Tone, empty_state, page_header, pill, section
from findback_frontend.views.claims import signed_in_user

NOTICE = "notifications-notice"
BADGE_SECONDS: Final = 30  # architecture section 6: the badge refreshes every 30 s

# Where each kind of notification leads. A chat's id is its claim's id.
_TO_CLAIMS: Final = frozenset({NotificationType.CLAIM_RECEIVED, NotificationType.CLAIM_REJECTED})


# How each kind looks: an icon and a status label with a tone.
KIND: Final[dict[NotificationType, tuple[str, str, Tone]]] = {
    NotificationType.CLAIM_RECEIVED: (icons.TAG, "New claim", "info"),
    NotificationType.CLAIM_ACCEPTED: (icons.CHECK, "Claim accepted", "good"),
    NotificationType.CLAIM_REJECTED: (icons.ALERT, "Claim declined", "bad"),
    NotificationType.NEW_MESSAGE: (icons.CHAT, "Message", "info"),
    NotificationType.CHAT_BLOCKED: (icons.LOCK, "Chat blocked", "bad"),
    NotificationType.ITEM_RETURNED: (icons.RETURN, "Returned", "good"),
}


def destination(notification: NotificationView) -> tuple[str, str | None]:
    if notification.type in _TO_CLAIMS:
        return routes.CLAIMS, None
    return routes.CHATS, notification.ref_id


def badge_label(count: int) -> str:
    return f"Notifications · {count} new" if count else "Notifications"


def sidebar_badge() -> None:
    """The sidebar link with the unread count (refreshed by its fragment)."""
    with open_api() as api:
        try:
            count = api.unread_count()
        except ApiError:
            count = 0
    st.page_link(
        routes.pages()[routes.NOTIFICATIONS],
        label=badge_label(count),
        icon=":material/notifications_active:" if count else ":material/notifications:",
    )


def _open(api: FindBackApi, notification: NotificationView) -> None:
    if not notification.read:
        try:
            api.mark_notification_read(notification.id)
        except ApiError as error:
            st.error(error_text(error))
            return
    page, target = destination(notification)
    routes.go(page, target)


def _mark(api: FindBackApi, notification: NotificationView) -> None:
    try:
        api.mark_notification_read(notification.id)
    except ApiError as error:
        st.error(error_text(error))
        return
    st.rerun()


def card(api: FindBackApi, notification: NotificationView) -> None:
    icon, kind, tone = KIND[notification.type]
    unread = "" if notification.read else " fb-unread"
    with st.container(key=f"fbnote-{notification.id}"):
        st.html(
            f'<div class="fb-note-head{unread}"><span class="fb-note-icon">{icon}</span>'
            + pill(kind, tone)
            + ('<span class="fb-dot" title="Unread"></span>' if not notification.read else "")
            + "</div>"
        )
        st.text(notification_text(notification))
        st.caption(posted_on(notification.updated_at))
        go, mark = st.columns(2)
        if go.button("Open", key=f"open-{notification.id}", type="primary"):
            _open(api, notification)
        if not notification.read and mark.button("Mark as read", key=f"read-{notification.id}"):
            _mark(api, notification)


def render() -> None:
    page_header(
        "Notifications",
        "Claims, decisions and messages about your items.",
        icons.BELL,
        ("Account", "Notifications"),
    )
    with open_api() as api:
        if signed_in_user(api, "Sign in to see notifications", "They are private to you.") is None:
            return
        notice = st.session_state.pop(NOTICE, None)
        if isinstance(notice, str):
            st.success(notice)
        with st.spinner("Loading notifications…"):
            try:
                notes = api.notifications()
            except ApiError as error:
                st.error(error_text(error))
                return
        waiting = sum(1 for note in notes if not note.read)
        section("Latest", f"{waiting} unread.")
        refresh, read_all = st.columns(2)
        if refresh.button("Refresh", icon=":material/refresh:"):
            st.rerun()
        if waiting and read_all.button("Mark all as read", icon=":material/done_all:"):
            try:
                api.mark_all_notifications_read()
            except ApiError as error:
                st.error(error_text(error))
            else:
                st.session_state[NOTICE] = "All notifications are marked as read."
                st.rerun()
        if not notes:
            empty_state(
                "Nothing new",
                "You will see claims, decisions and new messages here.",
                icons.CHECK,
            )
            return
        ordered = sorted(notes, key=lambda n: (n.read, -n.updated_at))
        earlier = False
        if waiting:
            st.html('<div class="fb-group">New</div>')
        for note in ordered:
            if note.read and not earlier:
                earlier = True
                if waiting:
                    st.html('<div class="fb-group">Earlier</div>')
            card(api, note)
