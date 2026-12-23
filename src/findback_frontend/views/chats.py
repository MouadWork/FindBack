"""Chats (``/chats``): the conversation that opens when a finder accepts a claim.

Messages are polled with the backend's cursor contract (architecture section 7.1): the
next poll sends the last ``nextCursor`` as ``after``, messages are merged by id, and a
truncated overlap reloads the chat from the start. Polling runs only while a chat is
open on this page, inside a Streamlit fragment, so the rest of the page is not redrawn.

Claim answers and proof notes are never shown here. Message text is the other person's
words: it is always displayed as plain text.
"""

import uuid
from dataclasses import dataclass, field
from html import escape
from typing import Final

import streamlit as st

from findback_contracts.account import DELETED_ACCOUNT_UID
from findback_contracts.ai import ScamCheckResponse
from findback_contracts.auth import MeResponse
from findback_contracts.chats import ChatView, MessageView
from findback_contracts.enums import ChatStatus, ClaimStatus, ReportTargetType, RiskLevel
from findback_contracts.limits import MESSAGE_MAX, MESSAGES_PAGE_MAX
from findback_frontend import routes
from findback_frontend.api_client import ApiError, FindBackApi
from findback_frontend.presentation import CLAIM_STATUS_LABELS, error_text, posted_on
from findback_frontend.session import open_api
from findback_frontend.ui import icons
from findback_frontend.ui.ai_help import features
from findback_frontend.ui.components import (
    Tone,
    empty_state,
    note,
    page_header,
    pill,
    section,
    timeline,
)
from findback_frontend.views import reporting
from findback_frontend.views.claims import signed_in_user

POLL_SECONDS: Final = 5
CHAT_NOT_FOUND: Final = "This conversation does not exist or is not one of yours."
MAX_PAGES: Final = 10  # per refresh; a longer chat continues on the next poll
THREADS = "chat-threads"  # chat id -> Thread
SEND_KEYS = "chat-send-keys"  # chat id -> (text, idempotency key)
ACTION_KEYS = "chat-action-keys"  # "block:<id>" / "return:<id>" -> key
CONFIRM = "chat-confirm"  # (action, chat id) waiting for confirmation
NOTICE = "chat-notice"
CLEAR = "chat-clear-input"  # chat id whose message box is emptied on the next run
SCAM_CONSENT: Final = "Also ask Google Gemini"
SCAM_CONSENT_HELP: Final = (
    "Sends the other person's latest messages to Google Gemini for this check, without e-mail "
    "addresses, links and long numbers. Without this box only FindBack's own rules are used and "
    "nothing leaves the server."
)
SCAM = "chat-scam"  # chat id -> last scam check

HANDOVER_STEPS: Final = ("Claim accepted", "Arrange the hand-over", "Item returned")
_STATUS_TONE: Final[dict[ChatStatus, Tone]] = {
    ChatStatus.OPEN: "good",
    ChatStatus.BLOCKED: "bad",
    ChatStatus.CLOSED: "info",
}
STATUS_TEXT: Final = {
    ChatStatus.OPEN: "Open",
    ChatStatus.BLOCKED: "Blocked",
    ChatStatus.CLOSED: "Closed: item returned",
}


@dataclass
class Thread:
    cursor: str | None = None
    messages: dict[str, MessageView] = field(default_factory=dict)


def _threads() -> dict[str, Thread]:
    threads: dict[str, Thread] = st.session_state.setdefault(THREADS, {})
    return threads


def refresh(api: FindBackApi, chat_id: str) -> list[MessageView]:
    """Fetch what is new since the stored cursor and return the whole thread, oldest first."""
    thread = _threads().get(chat_id) or Thread()
    for _ in range(MAX_PAGES):
        page = api.chat_messages(chat_id, thread.cursor)
        if page.overlap_truncated:
            thread = Thread()  # the server says: reload from the start
            continue
        for message in page.messages:
            thread.messages[message.id] = message  # merged by id: no duplicates
        if page.next_cursor is not None:
            thread.cursor = page.next_cursor
        if len(page.messages) < MESSAGES_PAGE_MAX:
            break
    _threads()[chat_id] = thread
    return sorted(thread.messages.values(), key=lambda m: (m.created_at, m.id))


def _key(name: str) -> str:
    keys: dict[str, str] = st.session_state.setdefault(ACTION_KEYS, {})
    return keys.setdefault(name, str(uuid.uuid4()))


def _forget(name: str) -> None:
    keys: dict[str, str] = st.session_state.setdefault(ACTION_KEYS, {})
    keys.pop(name, None)


def _send_key(chat_id: str, text: str) -> str:
    """The same key for a retry of the same text; a new one when the text changes."""
    keys: dict[str, tuple[str, str]] = st.session_state.setdefault(SEND_KEYS, {})
    previous = keys.get(chat_id)
    if previous is None or previous[0] != text:
        previous = (text, str(uuid.uuid4()))
        keys[chat_id] = previous
    return previous[1]


def _done(message: str) -> None:
    st.session_state.pop(CONFIRM, None)
    st.session_state[NOTICE] = message
    st.rerun()


# --- pieces -----------------------------------------------------------------------------


@dataclass(frozen=True)
class People:
    me: str
    other: str  # how the other participant is named on this page
    finder: bool  # the signed-in user found the item


def people_of(chat: ChatView, me: MeResponse, claimant_names: dict[str, str]) -> People:
    if me.uid == chat.finder_uid:
        return People(me.uid, claimant_names.get(chat.claim_id) or "the claimant", finder=True)
    return People(me.uid, "the finder", finder=False)


ACCOUNT_DELETED = "The other person deleted their account. No more messages can be sent."


def status_line(chat: ChatView, people: People) -> str:
    if chat.status is ChatStatus.BLOCKED:
        if chat.blocked_by == DELETED_ACCOUNT_UID:
            return ACCOUNT_DELETED
        if chat.blocked_by == people.me:
            return "You blocked this chat. No more messages can be sent."
        return "This chat was blocked. No more messages can be sent."
    if chat.status is ChatStatus.CLOSED:
        return "The item was handed over and the chat is closed."
    return "Arrange a safe hand-over in a busy public place."


def messages_view(chat: ChatView, people: People) -> None:
    with open_api() as api:
        try:
            messages = refresh(api, chat.id)
        except ApiError as error:
            st.error(error_text(error))
            return
    if not messages:
        st.caption("No messages yet. Say hello and agree on where to meet.")
    for message in messages:
        mine = message.sender_uid == people.me
        side = "me" if mine else "them"  # own messages on the right (``ui.theme``)
        with (
            st.container(key=f"fbmsg-{side}-{message.id}"),
            st.chat_message("user" if mine else "assistant", avatar=":material/person:"),
        ):
            who = "You" if mine else people.other
            st.caption(f"{who[0].upper()}{who[1:]} · {posted_on(message.created_at)}")
            st.text(message.text)


def compose(api: FindBackApi, chat: ChatView) -> None:
    box = f"message-{chat.id}"
    if st.session_state.get(CLEAR) == chat.id:
        st.session_state.pop(CLEAR, None)
        st.session_state[box] = ""
    with st.form(f"send-{chat.id}", border=False):
        text = st.text_area("Your message", key=box, max_chars=MESSAGE_MAX, height=90)
        sent = st.form_submit_button("Send", type="primary", icon=":material/send:")
    if not sent:
        return
    if not text.strip():
        st.error("Write a message first.")
        return
    try:
        api.send_message(chat.id, text, _send_key(chat.id, text))
    except ApiError as error:
        st.error(error_text(error))
        return
    st.session_state.setdefault(SEND_KEYS, {}).pop(chat.id, None)
    st.session_state[CLEAR] = chat.id
    st.rerun()


def show_scam_result(result: ScamCheckResponse) -> None:
    if result.risk_level is None:
        st.info(
            "No known warning sign was found, but this check is basic. That does not mean the "
            "chat is safe.",
            icon=":material/info:",
        )
    elif result.is_suspicious or result.risk_level is RiskLevel.WARNING:
        st.warning("Possible warning signs in this chat.", icon=":material/warning:")
        for reason in result.reasons:
            st.text(f"• {reason}")
    else:
        st.success("No warning signs were found. This is not a guarantee.")
    if result.advice:
        st.caption(result.advice)


def scam_panel(api: FindBackApi, chat: ChatView) -> None:
    """Fixed rules always run on the server; the cloud AI only helps when the box is ticked."""
    known = features(api)
    consent = False
    if known is not None and known.cloud_ai and not known.cloud_limit_reached:
        consent = st.checkbox(SCAM_CONSENT, key=f"scam-consent-{chat.id}", help=SCAM_CONSENT_HELP)
    if st.button("Check for scam signs", key=f"scam-{chat.id}", icon=":material/shield:"):
        try:
            st.session_state.setdefault(SCAM, {})[chat.id] = api.scam_check(
                chat.id, cloud_consent=consent
            )
        except ApiError as error:
            st.error(error_text(error))
    checked = st.session_state.get(SCAM, {}).get(chat.id)
    if isinstance(checked, ScamCheckResponse):
        show_scam_result(checked)
    st.caption("Never pay a fee or share codes, passwords or bank details to get an item back.")


def report_chat(api: FindBackApi, chat: ChatView) -> None:
    sent = reporting.report_form(
        api,
        ReportTargetType.CHAT,
        chat.id,
        key=chat.id,
        question="What went wrong?",
        confirm="I want to report this chat to the FindBack team.",
    )
    if sent:
        _done(reporting.SENT_TEXT)


def _confirm(api: FindBackApi, chat: ChatView, action: str) -> None:
    if action == "block":
        st.warning("Block this chat? Neither of you can send messages afterwards.")
        label = "Yes, block"
    else:
        st.warning(
            "Confirm the hand-over? The item is marked returned and the chat closes. "
            "This cannot be undone."
        )
        label = "Yes, it was returned"
    yes, no = st.columns(2)
    if yes.button(label, key=f"yes-{action}-{chat.id}", type="primary"):
        name = f"{action}:{chat.id}"
        try:
            if action == "block":
                api.block_chat(chat.id, _key(name))
            else:
                api.return_through_chat(chat.id, _key(name))
        except ApiError as error:
            st.error(error_text(error))
            return
        _forget(name)
        _done("You blocked this chat." if action == "block" else "Marked as returned. Thank you!")
    if no.button("Cancel", key=f"no-{action}-{chat.id}"):
        st.session_state.pop(CONFIRM, None)
        st.rerun()


def chat_panel(api: FindBackApi, chat: ChatView, people: People, claim: ClaimStatus | None) -> None:
    with st.container(key=f"fbpanel-chat-{chat.id}"):
        claim_text = CLAIM_STATUS_LABELS[claim] if claim is not None else "Accepted"
        st.html(
            f'<div class="fb-chat-head"><h2>{escape(chat.item_title or "Untitled item")}</h2>'
            f"{pill(STATUS_TEXT[chat.status], _STATUS_TONE[chat.status])}"
            f"<p>{escape(f'With {people.other} · Claim: {claim_text}')}</p></div>"
        )
        closed = chat.status is ChatStatus.CLOSED
        st.html(
            timeline(HANDOVER_STEPS, 3 if closed else 1, stopped=chat.status is ChatStatus.BLOCKED)
        )
        note(status_line(chat, people), icons.SHIELD)
        if st.button("View item", key=f"item-{chat.id}"):
            routes.go(routes.ITEM, chat.item_id)
        st.write("")
        live = chat.status is ChatStatus.OPEN and st.toggle(
            "Live updates", value=True, key=f"live-{chat.id}"
        )
        st.fragment(messages_view, run_every=POLL_SECONDS if live else None)(chat, people)
        if chat.status is ChatStatus.OPEN:
            compose(api, chat)
            actions = st.columns(2 if people.finder else 1)
            if people.finder and actions[1].button(
                "Item handed over", key=f"return-{chat.id}", icon=":material/task_alt:"
            ):
                st.session_state[CONFIRM] = ("return", chat.id)
            if actions[0].button("Block chat", key=f"block-{chat.id}", icon=":material/block:"):
                st.session_state[CONFIRM] = ("block", chat.id)
            pending = st.session_state.get(CONFIRM)
            if isinstance(pending, tuple) and pending[1] == chat.id:
                _confirm(api, chat, pending[0])
    with st.expander("Safety: scam check and report"):
        scam_panel(api, chat)
        st.divider()
        report_chat(api, chat)


# --- the page ---------------------------------------------------------------------------


def chat_list(chats: list[ChatView], selected: str) -> None:
    for chat in sorted(chats, key=lambda c: -c.updated_at):
        label = chat.item_title or "Untitled item"
        status = STATUS_TEXT[chat.status].split(":")[0]
        if st.button(
            f"{label} · {status}",
            key=f"open-{chat.id}",
            type="primary" if chat.id == selected else "secondary",
            width="stretch",
            wrap=True,  # the list column is narrow beside the sidebar: never cut the title
        ):
            routes.go(routes.CHATS, chat.id)


def _claim_details(
    api: FindBackApi, me: MeResponse, chat: ChatView
) -> tuple[People, ClaimStatus | None]:
    """Who the other person is and the claim's status. Answers and notes are not used."""
    if me.uid == chat.finder_uid:
        claims = {c.id: c for c in api.claims_received()}
        names = {claim_id: claim.claimant_name for claim_id, claim in claims.items()}
        found = claims.get(chat.claim_id)
        return people_of(chat, me, names), found.status if found else None
    mine = {c.id: c.status for c in api.my_claims()}
    return people_of(chat, me, {}), mine.get(chat.claim_id)


def render() -> None:
    page_header(
        "Chats",
        "Talk with the finder or the owner to arrange a hand-over.",
        icons.CHAT,
        ("My activity", "Chats"),
    )
    with open_api() as api:
        me = signed_in_user(api, "Sign in to see your chats", "Chats belong to your account.")
        if me is None:
            return
        notice = st.session_state.pop(NOTICE, None)
        if isinstance(notice, str):
            st.success(notice)
        with st.spinner("Loading chats…"):
            try:
                chats = api.list_chats()
            except ApiError as error:
                st.error(error_text(error))
                return
        if not chats:
            empty_state(
                "No chats yet",
                "A chat opens when a finder accepts a claim. Follow claims on the Claims page.",
                icons.CHAT,
            )
            if st.button("Go to claims", icon=":material/handshake:"):
                routes.go(routes.CLAIMS)
            return
        selected = st.query_params.get(routes.ITEM_QUERY, "")
        side, main = st.columns([1, 2.2], gap="large")
        with side:
            section("Conversations", f"{len(chats)} in total.")
            chat_list(chats, selected)
        with main:
            if not selected:
                empty_state("Pick a conversation", "Choose a chat from the list.", icons.CHAT)
                return
            try:
                chat = api.get_chat(selected)
                people, claim = _claim_details(api, me, chat)
            except ApiError as error:
                # The backend answers not_found for someone else's chat too, so this says
                # nothing about whether it exists; the shared text spoke of an "item".
                missing = error.code == "not_found"
                st.error(CHAT_NOT_FOUND if missing else error_text(error))
                return
            chat_panel(api, chat, people, claim)
