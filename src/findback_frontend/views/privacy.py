"""Privacy and AI, stated as they are on this server.

Each feature's line shows whether it works now, from what the server says
(``GET /ai/features``), and what it may read. If the server does not say, the page does not
guess. The rules in the text hold in every setting.
"""

from collections.abc import Sequence

import streamlit as st

from findback_contracts.account import DELETE_CONFIRMATION
from findback_frontend.api_client import ApiError, FindBackApi
from findback_frontend.presentation import error_text
from findback_frontend.session import config, open_api
from findback_frontend.ui import icons
from findback_frontend.ui.ai_help import GEMINI_TERMS, AiHelp, ai_help, features
from findback_frontend.ui.components import (
    Tone,
    auth_link,
    feature_rows,
    flow,
    note,
    page_header,
    section,
    tile,
)

PHOTO_FLOW = (
    (icons.UPLOAD, "You add a photo", "It is sent to the FindBack server only."),
    (
        icons.SERVER,
        "Server check",
        "ID documents and bank cards are blocked when the check runs.",
    ),
    (
        icons.EYE_OFF,
        "You review and blur",
        "You approve it yourself; possibly private areas can be blurred.",
    ),
    (
        icons.SHIELD,
        "Approved thumbnail",
        "Only a small thumbnail without metadata, with the areas you chose blurred and "
        "approved by the server, is published.",
    ),
)

type Row = tuple[str, str, str, str, Tone]

ALWAYS_ON: tuple[Row, ...] = (
    (
        icons.TAG,
        "Reports, search filters, claims, chats and notifications",
        "Everything needed to return an item works without any AI.",
        "Always on",
        "good",
    ),
    (
        icons.LINK,
        "Compare details",
        "Lists exactly which public details two posts share, with fixed rules.",
        "Always on",
        "good",
    ),
    (
        icons.EYE_OFF,
        "Blur editor",
        "Suggests possible faces, codes and cards. A suggestion is blurred only if you accept it.",
        "Always on",
        "good",
    ),
)
DETECTION_TEXT = (
    "Outlines the objects in your photo so that you can pick yours. Runs on the FindBack "
    "server only, never in the cloud. Its results are hints: it never decides a category, a "
    "match or who owns an item, and people are never listed."
)
CHECK_TEXT = (
    "Looks for ID documents and bank cards with an AI on the FindBack server, never in the "
    "cloud. When it is unavailable, your own review is the protection."
)
# (icon, title, text, reads a photo, has a version without AI). The AI is the server's own or
# Google Gemini.
AI_FEATURES = (
    (
        icons.IMAGE,
        "Suggest details from the photo",
        "Reads only the approved, blurred thumbnail, never the original, and only the object "
        "you chose. It fills empty fields; you review everything.",
        True,
        False,
    ),
    (
        icons.SPARK,
        "Find possible matches",
        "Reads the public details of the posts it compares. It answers with a rating, never "
        "with a decision.",
        False,
        False,
    ),
    (
        icons.SEARCH,
        "Smart search",
        "Reads the words you typed and turns them into filters. Without an AI, fixed rules do it.",
        False,
        True,
    ),
    (
        icons.HELP,
        "Suggest ownership questions",
        "Reads the title and description of your post. Without an AI you get standard questions.",
        False,
        True,
    ),
    (
        icons.CHAT,
        "Chat safety check",
        "Fixed rules always look for signs of a scam. With an AI, the other person's latest "
        "messages are read too. Before Google Gemini reads them, email addresses, links and "
        "numbers are removed.",
        False,
        True,
    ),
)
AI_STATE: dict[AiHelp, tuple[str, Tone]] = {
    AiHelp.CLOUD: ("Google Gemini", "info"),
    AiHelp.SERVER: ("On this server", "good"),
    AiHelp.CHOICE: ("On this server, Gemini if you tick it", "good"),
    AiHelp.LIMIT: ("Back tomorrow", "warn"),
    AiHelp.OFF: ("Not available now", "neutral"),
}
NO_AI: tuple[str, Tone] = ("On, without AI", "good")
NOT_KNOWN: tuple[str, Tone] = ("Status not known", "neutral")
CLOUD_RULES = (
    "Google Gemini is a cloud service. FindBack sends it something only when you press a "
    "button that says so, or tick the box beside it, and only for that one request: the "
    "approved thumbnail, the public details of posts, your search words, or chat messages "
    "without contact details. " + GEMINI_TERMS
)
NEVER_SENT = (
    "Never sent to a cloud AI: original photos, private details, claim answers, your email "
    "address and your account."
)
DEMO_LIMITS = (
    "This is a local demonstration: accounts and posts live in the Firebase emulator on this "
    "computer and disappear when it stops."
)
# Owner decision Q2, option (c): export and deletion exist (amendment AD1). Shown in
# every environment.
ACCOUNT_LIMITS = (
    "You can edit or delete your own posts on My posts; claims and chats about a deleted "
    "post stay with the people in them. Here you can download "
    "a copy of your data or delete your whole account."
)
EXPORT_TEXT = (
    "A JSON file with everything FindBack stores about you: your posts and their private "
    "details, the claims you made with your answers, your chats with the messages you sent, "
    "your notifications and the reports you filed. Other people's messages are not "
    "included: they belong to them."
)
EXPORT_STATE = "account-export-json"
EXPORT_FILE = "findback-my-data.json"
DELETE_TEXT = (
    "This cannot be undone. Your posts, their photos and private details, your pending "
    "claims and your notifications are deleted. Chats and decided claims you share with "
    "someone else stay for them, without your name: your messages show as "
    "\u201cDeleted account\u201d and an open chat is closed for good. You are signed out "
    "everywhere. Download your data first if you want a copy."
)
DELETE_WORD_KEY = "account-delete-word"
DELETE_TICKET_STATE = "account-delete-ticket"
DELETE_LABEL = f"Type {DELETE_CONFIRMATION} to confirm"
DELETE_DONE = "Your account was deleted. Finish signing out to clear this browser's session."
SIGN_IN_FOR_DATA = "Sign in to download a copy of your data or delete your account."

SAFEGUARDS = (
    (
        icons.CARD,
        "ID and card photos",
        "Blocked when the automatic check runs. It is not always available, so please review "
        "your photo yourself.",
    ),
    (
        icons.IMAGE,
        "Originals never stored",
        "The original photo is held in memory only, then discarded.",
    ),
    (
        icons.LOCK,
        "Private details stay private",
        "What only the owner knows is used to check claims and never shown publicly.",
    ),
    (
        icons.USER,
        "No account IDs in public",
        "The public view of an item never shows the owner's account ID.",
    ),
    (
        icons.SHIELD,
        "Secure sessions",
        "HttpOnly session cookies, checked by the server on every request.",
    ),
    (
        icons.SERVER,
        "Server-side permissions",
        "The server decides who may change what; the page cannot override it.",
    ),
)


def ai_rows(api: FindBackApi) -> list[Row]:
    """One line per feature that needs a model on the server or an AI, with its state now."""
    known = features(api)
    if known is None:
        detection = check = NOT_KNOWN
    else:
        off = AI_STATE[AiHelp.OFF]
        detection = ("On this server", "good") if known.detection else off
        check = ("On this server", "good") if known.server_photo_ai else off
    rows: list[Row] = [
        (icons.SCAN, "Object detection", DETECTION_TEXT, *detection),
        (icons.CARD, "Automatic photo check", CHECK_TEXT, *check),
    ]
    for icon, title, text, photo, basic in AI_FEATURES:
        help_ = ai_help(api, photo=photo)
        state = NOT_KNOWN if known is None else AI_STATE[help_]
        if known is not None and basic and help_ in (AiHelp.OFF, AiHelp.LIMIT):
            state = NO_AI
        rows.append((icon, title, text, *state))
    return rows


def safeguards(tiles: Sequence[tuple[str, str, str]]) -> None:
    for start in range(0, len(tiles), 3):
        with st.container(key=f"fbtiles-{start}"):
            row = st.columns(3, gap="medium")
            for column, (icon, title, text) in zip(row, tiles[start : start + 3], strict=True):
                column.html(tile(icon, title, text))


def render() -> None:
    page_header(
        "Privacy & AI",
        "What FindBack protects, and which features work right now.",
        icons.SHIELD,
        ("Trust & safety", "Privacy & AI"),
    )
    section("How a photo is protected", "Every photo goes through the same four steps.")
    flow(PHOTO_FLOW)

    section("Built-in safeguards", "Enforced by the server, not just by this page.")
    safeguards(SAFEGUARDS)

    section("Works without AI", "No model and no outside service is involved.")
    feature_rows(ALWAYS_ON)

    section("Helped by AI", "Optional extras. If one is not available, the rest still works.")
    with open_api() as api:
        feature_rows(ai_rows(api))
    note(CLOUD_RULES, icons.SPARK)
    note(NEVER_SENT, icons.LOCK)
    if config().dev_tools:
        note(DEMO_LIMITS)
    your_data()


def your_data() -> None:
    section("Your data", "Download a copy, or delete your account.")
    note(ACCOUNT_LIMITS, icons.USER)
    ticket = st.session_state.get(DELETE_TICKET_STATE)
    if isinstance(ticket, str):
        st.success(DELETE_DONE, icon=":material/check_circle:")
        auth_link("Finish signing out", config().logout_complete_url(ticket), icon=icons.LOGOUT)
        return
    with open_api() as api:
        if not api.signed_in:
            note(SIGN_IN_FOR_DATA, icons.LOCK)
            return
        left, right = st.columns(2, gap="large")
        with left, st.container(key="fbpanel-export"):
            export_panel(api)
        with right, st.container(key="fbpanel-delete"):
            delete_panel(api)


def export_panel(api: FindBackApi) -> None:
    st.markdown("**Download my data**")
    st.caption(EXPORT_TEXT)
    if st.button("Prepare my data", icon=":material/download:"):
        try:
            export = api.export_account()
        except ApiError as error:
            st.error(error_text(error))
            return
        st.session_state[EXPORT_STATE] = export.model_dump_json(indent=2)
    prepared = st.session_state.get(EXPORT_STATE)
    if isinstance(prepared, str):
        st.download_button(
            "Download my data (JSON)",
            prepared,
            file_name=EXPORT_FILE,
            mime="application/json",
            icon=":material/file_download:",
            on_click="ignore",
        )


def delete_panel(api: FindBackApi) -> None:
    st.markdown("**Delete my account**")
    st.warning(DELETE_TEXT, icon=":material/warning:")
    typed = st.text_input(DELETE_LABEL, key=DELETE_WORD_KEY, max_chars=len(DELETE_CONFIRMATION))
    ready = typed == DELETE_CONFIRMATION
    if st.button(
        "Delete my account",
        type="primary",
        icon=":material/delete_forever:",
        disabled=not ready,
    ):
        try:
            deleted = api.delete_account()
        except ApiError as error:
            st.error(error_text(error))
            return
        st.session_state.pop(EXPORT_STATE, None)
        st.session_state[DELETE_TICKET_STATE] = deleted.ticket
        st.rerun()
