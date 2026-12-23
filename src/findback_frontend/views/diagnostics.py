"""Diagnostics (``/diagnostics``): is everything reachable and switched on? (decision D9)

Development and test only: the backend does not have the route in production, and the
page then says so. Signed-in users only. It shows fixed status labels: the server never
sends a key, project ID, host, model name or error message, and this check never
calls an AI provider or runs object detection.
"""

import streamlit as st

from findback_frontend import routes
from findback_frontend.api_client import ApiError
from findback_frontend.presentation import ERROR_TEXT, DiagnosticLine, diagnostic_lines
from findback_frontend.session import config, open_api
from findback_frontend.ui import icons
from findback_frontend.ui.components import Tone, feature_rows, note, page_header
from findback_frontend.views.claims import signed_in_user

NOT_AVAILABLE = (
    "Diagnostics are not available on this server. They exist only in development and test."
)
FAILED = "The diagnostics check failed. Please try again."
_ICONS = {
    "Backend": icons.SERVER,
    "Firestore": icons.SERVER,
    "Object detection": icons.IMAGE,
}


def failure_text(error: ApiError) -> str:
    """Fixed wording only: unlike other pages, never the server's own message."""
    return ERROR_TEXT.get(error.code, FAILED)


def row(line: DiagnosticLine) -> tuple[str, str, str, str, Tone]:
    tone: Tone = "bad" if line.problem else "neutral" if line.status == "Off" else "good"
    mark = "⚠" if line.problem else "●"
    icon = _ICONS.get(line.title, icons.CPU)
    return icon, line.title, line.text, f"{mark} {line.status}", tone


def not_available() -> None:
    st.info(NOT_AVAILABLE)
    st.page_link(routes.pages()[routes.DASHBOARD], label="Back to the dashboard")


def render() -> None:
    page_header(
        "Diagnostics",
        "Development only: the state of this FindBack server.",
        icons.CPU,
        ("Trust & safety", "Diagnostics"),
    )
    if not config().dev_tools:  # not routed in production; never ask the server either
        not_available()
        return
    with open_api() as api:
        if (
            signed_in_user(
                api, "Sign in to see diagnostics", "Only signed-in users can run this check."
            )
            is None
        ):
            return
        if st.button("Check again", icon=":material/refresh:"):
            st.rerun()
        with st.spinner("Checking…"):
            try:
                report = api.diagnostics()
            except ApiError as error:
                st.error(failure_text(error))
                return
    if report is None:
        not_available()
        return
    lines = diagnostic_lines(report)
    if any(line.problem for line in lines):
        st.warning("Something needs attention. See the details below.")
    else:
        st.success("Everything that is switched on is working.")
    feature_rows([row(line) for line in lines])
    note(
        "Status labels only: no key, address or configuration value is ever shown. "
        "AI providers are not called and object detection is not run by this check.",
        icons.LOCK,
    )
