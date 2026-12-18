"""Privacy and AI status, stated as they are on this server.

The page never claims an AI feature is live or switched off. This frontend cannot see
the server's AI settings (diagnostics exist in development only), so the wording states
the rules that hold either way: where each kind of AI runs and what it may receive.
"""

from html import escape

import streamlit as st

from findback_frontend.session import config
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
        "Approved thumbnail",
        "Only a small thumbnail without metadata, with the areas you chose blurred and "
        "approved by the server, is published.",
    ),
)

AI_STATUS = (
    "AI on this server is optional and set up by its administrator. **Local AI** (Ollama) "
    "runs on the FindBack server itself, so what it reads does not leave the server. "
    "**Cloud AI** (Google Gemini) stays off until a key is set, and private content is "
    "never sent to it. With no AI switched on, no data goes to any AI service and every "
    "feature below still works."
)
AI_FEATURES = (
    "- The automatic **sensitive-photo check** needs a local AI that can read photos; "
    "without one it answers *unavailable* (it never uses the cloud). Your own review is "
    "the protection, and ID/card blocking applies when a check runs.\n"
    "- **Matching**: \u201cCompare details (no AI)\u201d always works and lists exactly "
    "which public details agree. \u201cFind possible matches\u201d lets the server's AI "
    "check those candidates, only when an AI is switched on, and says so instead of "
    "guessing. Its explanation is the same list of details, never text written by the AI.\n"
    "- **Smart search** reads your search on the FindBack server, with the local AI when "
    "it is switched on, otherwise with a keyword parser. Your search text goes to the cloud AI "
    "(Google Gemini) only if you tick \u201cAllow cloud AI help for this search\u201d, for "
    "that one search, and only if Gemini is switched on; otherwise the keyword parser "
    "answers. The box is unticked again after every search.\n"
    "- **Suggest details from the photo** uses only the approved, blurred thumbnail, "
    "never the original, and needs an AI provider; without one you fill in the details "
    "yourself. It only fills empty fields.\n"
    "- **Cloud AI only when you tick it.** Matching and photo suggestions use the FindBack "
    "server's own AI. Public item details (for matching) or the approved thumbnail (for "
    "a suggestion) go to Google Gemini only if Gemini is switched on and you tick "
    "\u201cAllow cloud AI help\u201d for that one check or suggestion. The box is "
    "unticked again afterwards.\n"
    "- **Object detection** (\u201cDetected in this photo\u201d) runs on the FindBack "
    "server only, never in the cloud, and only once the administrator installs a verified "
    "model. Its results are hints: it never decides a category, a match or who owns an "
    "item, and people are never listed.\n"
    "- Private content (chat messages, original photos, private details, claim answers) "
    "is never sent to a cloud AI."
)
DEMO_LIMITS = (
    "This is a local demonstration: data lives in the Firebase emulator on this "
    "computer and disappears when it stops. Sign-in uses the emulator's development "
    "accounts. Real Google sign-in needs separate approval. Local AI and object "
    "detection are on only if the person running the demo switched them on."
)
# A fact about the app, not a promise: no account deletion or data export exists yet
# (owner decision Q2, docs/pending_decisions.md). Shown in every environment.
ACCOUNT_LIMITS = (
    "You can edit or delete your own posts on My posts; claims and chats about a deleted "
    "post stay with the people in them. Deleting your whole account or downloading a copy "
    "of your data is not available in the app yet."
)
PRODUCTION_LIMITS = (
    "AI providers are switched on only with separate approval. Until then, each "
    "feature above works as described without them."
)

SAFEGUARDS = (
    (
        icons.CARD,
        "ID and card photos",
        "Blocked when the automatic check runs. It needs a local AI that reads photos, so "
        "please review your photo yourself.",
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


def photo_flow() -> None:
    stages = "".join(
        f'<div class="stage"><div class="n">{step.upper()}</div><div class="ico">{icon}</div>'
        f"<h4>{escape(title)}</h4><p>{escape(text)}</p></div>"
        for step, icon, title, text in PHOTO_FLOW
    )
    st.html(f'<div class="fb-flow">{stages}</div>')


def render() -> None:
    page_header(
        "Privacy & AI",
        "What FindBack protects, and what is switched on today.",
        icons.SHIELD,
        ("Trust & safety", "Privacy & AI"),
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
        st.warning(AI_STATUS, icon=":material/smart_toy:")
        st.markdown(AI_FEATURES)
    with right, st.container(key="fbpanel-limits"):
        st.html(
            '<div class="fb-sub"><div class="num">i</div><div><h4>Current limitations</h4>'
            "</div></div>"
        )
        note(DEMO_LIMITS if config().dev_tools else PRODUCTION_LIMITS)
        note(ACCOUNT_LIMITS, icons.LOCK)
