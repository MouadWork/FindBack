"""Reporting a post or a chat to the FindBack team (``POST /reports``).

The original app offers "Report post" on an item's page to any signed-in user who did not
post it, and "Report" in a chat. Both use this form. Reports are write-only: nobody can
read them through the API (``reports.read.never``).
"""

import uuid

import streamlit as st

from findback_contracts.enums import ReportTargetType
from findback_contracts.items import ItemPublic
from findback_contracts.limits import REPORT_REASON_MAX, REPORT_REASON_MIN
from findback_frontend import routes
from findback_frontend.api_client import ApiError, FindBackApi
from findback_frontend.presentation import error_text
from findback_frontend.ui import icons
from findback_frontend.ui.components import note

REPORT_KEYS = "report-keys"  # "<target type>:<id>" -> idempotency key, kept until it succeeds
POST_SENT = "report-post-sent"  # the item id whose report was just sent
SENT_TEXT = "Thank you. Your report was sent to the FindBack team."
CONFIRM_REQUIRED = "Tick the box to confirm the report."
LENGTH_TEXT = f"Describe the problem in {REPORT_REASON_MIN} to {REPORT_REASON_MAX} characters."
POST_QUESTION = "What is wrong with this post?"
POST_CONFIRM = "I want to report this post to the FindBack team."
OWN_POST_NOTE = (
    "This is your post. Edit it, mark it returned, read your private proof notes or "
    "delete it on My posts."
)
POST_NOTE = (
    "Report a post that is fake, offensive, asks for money or shows private data. "
    "The poster is not told who reported it."
)


def report_form(
    api: FindBackApi,
    target_type: ReportTargetType,
    target_id: str,
    *,
    key: str,
    question: str,
    confirm: str,
) -> bool:
    """The reason, a confirmation box and "Send report". True once the report is sent."""
    with st.form(f"report-{key}", border=False):
        reason = st.text_area(
            question,
            key=f"report-reason-{key}",
            max_chars=REPORT_REASON_MAX,
            help=f"{REPORT_REASON_MIN} to {REPORT_REASON_MAX} characters.",
        )
        sure = st.checkbox(confirm, key=f"sure-{key}")
        if not st.form_submit_button("Send report", icon=":material/flag:"):
            return False
    text = reason.strip()
    if not sure:
        st.error(CONFIRM_REQUIRED)
        return False
    if not REPORT_REASON_MIN <= len(text) <= REPORT_REASON_MAX:
        st.error(LENGTH_TEXT)
        return False
    keys: dict[str, str] = st.session_state.setdefault(REPORT_KEYS, {})
    name = f"{target_type.value}:{target_id}"
    try:
        api.report(target_type, target_id, text, keys.setdefault(name, str(uuid.uuid4())))
    except ApiError as error:
        st.error(error_text(error))
        return False
    keys.pop(name, None)
    return True


def post_actions(api: FindBackApi, item: ItemPublic) -> None:
    """For the poster, the way to My posts; for other signed-in users, "Report this post".

    The poster's actions stay on My posts (one place, one set of confirmations); the
    original app showed them on the item page as well.
    """
    if st.session_state.get(POST_SENT) == item.id:
        st.success(SENT_TEXT)
        return
    if not api.signed_in:
        return
    try:
        own = {mine.id for mine in api.my_items()}
    except ApiError:
        return  # unknown whose post this is: offer nothing rather than guess
    if item.id in own:
        note(OWN_POST_NOTE, icons.USER)
        if st.button("Open My posts", icon=":material/arrow_forward:", key=f"mine-{item.id}"):
            routes.go(routes.MY_POSTS)
        return
    with st.expander("Report this post", icon=":material/flag:"):
        note(POST_NOTE, icons.HELP)
        sent = report_form(
            api,
            ReportTargetType.ITEM,
            item.id,
            key=f"item-{item.id}",
            question=POST_QUESTION,
            confirm=POST_CONFIRM,
        )
    if sent:
        st.session_state[POST_SENT] = item.id
        st.rerun()
