"""Privacy and AI status, stated as they are on this server."""

from html import escape

import streamlit as st

from findback_frontend.ui import icons
from findback_frontend.ui.components import note, page_header, section, tile

PHOTO_FLOW = (
    ("Step 1", icons.UPLOAD, "You add a photo", "It is sent to the FindBack server only."),
    (
        "Step 2",
        icons.SERVER,
        "Server check",
        "ID documents and bank cards are blocked when the check runs.",
    ),
    (
        "Step 3",
        icons.EYE_OFF,
        "You review and blur",
        "You approve it yourself; possibly private areas can be blurred.",
    ),
    (
        "Step 4",
        icons.SHIELD,
        "Signed thumbnail",
        "Only a small blurred thumbnail, signed by the server, is published.",
    ),
)

SAFEGUARDS = (
    (icons.CARD, "IDs and cards blocked", "Photos of ID documents and bank cards are refused."),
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


def photo_flow() -> None:
    stages = "".join(
        f'<div class="stage"><div class="n">{step.upper()}</div><div class="ico">{icon}</div>'
        f"<h4>{escape(title)}</h4><p>{escape(text)}</p></div>"
        for step, icon, title, text in PHOTO_FLOW
    )
    st.html(f'<div class="fb-flow">{stages}</div>')


def render() -> None:
    page_header(
        "Privacy & AI", "What FindBack protects, and what is switched on today.", icons.SHIELD
    )
    section("How a photo is protected", "Every photo goes through the same four steps.")
    photo_flow()

    section("Built-in safeguards", "Enforced by the server, not just by this page.")
    for start in range(0, len(SAFEGUARDS), 3):
        row = st.columns(3, gap="medium")
        for column, (icon, title, text) in zip(row, SAFEGUARDS[start : start + 3], strict=True):
            column.html(tile(icon, title, text))

    section("AI status on this server")
    left, right = st.columns([1.3, 1], gap="large")
    with left, st.container(key="fbpanel-ai"):
        st.warning(
            "No AI provider is connected. Gemini (cloud) and Ollama (local) are **not** "
            "connected, so no data is sent to any AI service.",
            icon=":material/smart_toy:",
        )
        st.markdown(
            "- The automatic **sensitive-photo check** answers *unavailable*: your own review "
            "is the protection, and ID/card blocking applies when a check runs.\n"
            "- **Matching** needs an AI provider and says so instead of guessing.\n"
            "- **Search** uses a local keyword parser on the server.\n"
            "- When AI is connected: private content (chat messages, original photos, "
            "private details, claim answers) is never sent to a cloud AI."
        )
    with right, st.container(key="fbpanel-limits"):
        st.html(
            '<div class="fb-sub"><div class="num">i</div><div><h4>Current limitations</h4>'
            "</div></div>"
        )
        note(
            "This is a local demonstration: data lives in the Firebase emulator on this "
            "computer and disappears when it stops. Sign-in uses the emulator's development "
            "accounts. Real Google sign-in and AI providers need separate approval."
        )
