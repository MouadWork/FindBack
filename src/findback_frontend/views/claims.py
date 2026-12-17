"""Claims (``/claims``): mine, the ones on my found items, and the claim form.

The backend decides everything: who may claim, who may see a claim and who may decide
it. This page only shows its answers. Answers and proof notes are shown to the two
people the backend sends them to, and never logged.
"""

import uuid
from collections.abc import Sequence
from html import escape

import streamlit as st

from findback_contracts.auth import MeResponse
from findback_contracts.claims import ClaimView, FinderClaimView
from findback_contracts.enums import ClaimDecision, ClaimStatus
from findback_contracts.items import ItemPublic
from findback_contracts.limits import ANSWER_MAX
from findback_frontend import routes
from findback_frontend.api_client import ApiError, FindBackApi
from findback_frontend.presentation import (
    CLAIM_STATUS_LABELS,
    answer_problems,
    claim_blocker,
    error_text,
    posted_on,
)
from findback_frontend.session import open_api
from findback_frontend.ui import icons
from findback_frontend.ui.components import (
    empty_state,
    note,
    page_header,
    section,
    sign_in_button,
    sign_in_note,
    sub_heading,
    timeline,
)

CLAIM_KEYS = "claim-submit-keys"  # item id -> idempotency key, kept across reruns
DECISION_KEYS = "claim-decision-keys"  # claim id -> idempotency key
NOTICE = "claims-notice"
SENT = "claim-sent"  # item id of a claim just sent
DECLINING = "claim-declining"  # claim id waiting for the finder to confirm a decline
CLAIM_STEPS = ("Claim sent", "Finder's decision", "Hand-over in chat")

_TONES = {
    ClaimStatus.PENDING: "fb-open",
    ClaimStatus.ACCEPTED: "fb-found",
    ClaimStatus.REJECTED: "fb-lost",
}


def signed_in_user(api: FindBackApi, title: str, why: str) -> MeResponse | None:
    """The signed-in user, or None after showing how to sign in (or what went wrong)."""
    if api.signed_in:
        try:
            return api.me()
        except ApiError as error:
            if error.code != "unauthenticated":
                st.error(error_text(error))
                return None
    with st.container(key="fbpanel-signin"):
        sub_heading("1", title, why)
        note(sign_in_note(), icons.LOCK)
        sign_in_button()
    return None


def status_badge(status: ClaimStatus) -> str:
    return f'<span class="fb-badge {_TONES[status]}">{escape(CLAIM_STATUS_LABELS[status])}</span>'


def _key(store: str, name: str) -> str:
    keys: dict[str, str] = st.session_state.setdefault(store, {})
    return keys.setdefault(name, str(uuid.uuid4()))


def _forget(store: str, name: str) -> None:
    keys: dict[str, str] = st.session_state.setdefault(store, {})
    keys.pop(name, None)


def claim_timeline(status: ClaimStatus) -> str:
    """Where a claim stands: waiting, declined (a dead end) or accepted (chat open)."""
    if status is ClaimStatus.PENDING:
        return timeline(CLAIM_STEPS, 1)
    if status is ClaimStatus.REJECTED:
        return timeline(CLAIM_STEPS, 1, stopped=True)
    return timeline(CLAIM_STEPS, 2)


def _numbered(answers: Sequence[str]) -> None:
    for number, answer in enumerate(answers, start=1):
        st.text(f"{number}. {answer}")


# --- the claim form (shown on item details) -------------------------------------------


def _blocker(api: FindBackApi, item: ItemPublic) -> str | None:
    own: set[str] = set()
    claimed: set[str] = set()
    signed_in = api.signed_in
    if signed_in:
        try:
            own = {mine.id for mine in api.my_items()}
            claimed = {claim.item_id for claim in api.my_claims()}
        except ApiError as error:
            if error.code != "unauthenticated":
                return error_text(error)
            signed_in = False
    return claim_blocker(item, signed_in=signed_in, own_ids=own, claimed_ids=claimed)


def claim_section(item: ItemPublic) -> None:
    sub_heading("✋", "Is this yours?", "Claim it by answering the finder's questions.")
    if st.session_state.get(SENT) == item.id:
        st.success("Your claim was sent. The finder will accept or decline it.")
        if st.button("Follow my claims", icon=":material/arrow_forward:"):
            st.session_state.pop(SENT, None)
            routes.go(routes.CLAIMS)
        return
    with open_api() as api:
        blocker = _blocker(api, item)
        if blocker is not None:
            note(blocker, icons.LOCK)
            if blocker.startswith("Sign in"):
                sign_in_button()
            return
        with st.form(f"claim-{item.id}", border=False):
            if item.questions:
                note("Only the finder sees your answers.", icons.EYE_OFF)
            else:
                st.caption("The finder asked no questions: your claim is sent with your name.")
            answers = [
                st.text_area(question, key=f"claim-{item.id}-{number}", max_chars=ANSWER_MAX)
                for number, question in enumerate(item.questions)
            ]
            submitted = st.form_submit_button(
                "Send my claim", type="primary", icon=":material/send:"
            )
        if not submitted:
            return
        problems = answer_problems(item.questions, answers)
        for problem in problems:
            st.error(problem)
        if problems:
            return
        try:
            api.submit_claim(
                item.id, [answer.strip() for answer in answers], _key(CLAIM_KEYS, item.id)
            )
        except ApiError as error:
            st.error(error_text(error))
            return
    _forget(CLAIM_KEYS, item.id)
    st.session_state[SENT] = item.id
    st.rerun()


# --- the Claims page ------------------------------------------------------------------


def _order[C: ClaimView](claims: Sequence[C]) -> list[C]:
    """Pending first, newest first within each group."""
    return sorted(claims, key=lambda c: (c.status is not ClaimStatus.PENDING, -c.created_at))


def _decide(api: FindBackApi, claim: ClaimView, decision: ClaimDecision) -> None:
    try:
        api.decide_claim(claim.id, decision, _key(DECISION_KEYS, claim.id))
    except ApiError as error:
        st.error(error_text(error))
        return
    _forget(DECISION_KEYS, claim.id)
    st.session_state.pop(DECLINING, None)
    verb = "accepted" if decision is ClaimDecision.ACCEPTED else "declined"
    st.session_state[NOTICE] = f"You {verb} the claim from {claim.claimant_name or 'a user'}."
    st.rerun()


def received_card(api: FindBackApi, claim: FinderClaimView) -> None:
    with st.container(key=f"fbclaim-received-{claim.id}"):
        st.html(f"<div>{status_badge(claim.status)}</div>")
        st.text(claim.item_title or "Untitled item")
        st.caption(f"Claimed by {claim.claimant_name or 'a user'} on {posted_on(claim.created_at)}")
        st.html(claim_timeline(claim.status))
        answers, notes = st.columns(2, gap="medium")
        with answers:
            st.caption("Their answers")
            if claim.answers:
                _numbered(claim.answers)
            else:
                st.text("No questions were asked.")
        with notes:
            st.caption("Your private proof notes")
            st.text(claim.expected_details or "None saved.")
        if claim.status is ClaimStatus.PENDING:
            accept, decline, view = st.columns(3)
            if accept.button(
                "Accept", key=f"accept-{claim.id}", type="primary", icon=":material/check:"
            ):
                _decide(api, claim, ClaimDecision.ACCEPTED)
            if decline.button("Decline", key=f"decline-{claim.id}", icon=":material/close:"):
                st.session_state[DECLINING] = claim.id
            if st.session_state.get(DECLINING) == claim.id:
                _confirm_decline(api, claim)
        else:
            chat, _, view = st.columns(3)
            if claim.status is ClaimStatus.ACCEPTED and chat.button(
                "Open chat", key=f"chat-received-{claim.id}", type="primary"
            ):
                routes.go(routes.CHATS, claim.id)  # a chat's id is its claim's id
        if view.button("View item", key=f"view-received-{claim.id}"):
            routes.go(routes.ITEM, claim.item_id)


def _confirm_decline(api: FindBackApi, claim: FinderClaimView) -> None:
    st.warning(
        f"Decline the claim from {claim.claimant_name or 'this user'}? They are told it was "
        "not accepted, and this cannot be undone."
    )
    yes, no = st.columns(2)
    if yes.button("Yes, decline", key=f"yes-decline-{claim.id}", type="primary"):
        _decide(api, claim, ClaimDecision.REJECTED)
    if no.button("Keep it pending", key=f"no-decline-{claim.id}"):
        st.session_state.pop(DECLINING, None)
        st.rerun()


def my_claim_card(claim: ClaimView) -> None:
    with st.container(key=f"fbclaim-mine-{claim.id}"):
        st.html(f"<div>{status_badge(claim.status)}</div>")
        st.text(claim.item_title or "Untitled item")
        st.caption(f"Sent on {posted_on(claim.created_at)}")
        st.html(claim_timeline(claim.status))
        if claim.status is ClaimStatus.ACCEPTED:
            note("The finder accepted your claim. Arrange the hand-over in the chat.", icons.CHECK)
            if st.button("Open chat", key=f"chat-mine-{claim.id}", type="primary"):
                routes.go(routes.CHATS, claim.id)
        if claim.answers:
            with st.expander("My answers"):
                _numbered(claim.answers)
        if st.button("View item", key=f"view-mine-{claim.id}"):
            routes.go(routes.ITEM, claim.item_id)


def render() -> None:
    page_header(
        "Claims",
        "Follow your claims and answer claims on items you found.",
        icons.CHECK,
        ("My activity", "Claims"),
    )
    with open_api() as api:
        if signed_in_user(api, "Sign in to see claims", "Claims belong to your account.") is None:
            return
        notice = st.session_state.pop(NOTICE, None)
        if isinstance(notice, str):
            st.success(notice)
        with st.spinner("Loading claims…"):
            try:
                received = api.claims_received()
                mine = api.my_claims()
            except ApiError as error:
                st.error(error_text(error))
                return
        waiting = sum(1 for claim in received if claim.status is ClaimStatus.PENDING)
        inbox, sent = st.tabs([f"Received · {waiting} waiting", f"Sent · {len(mine)}"])
        with inbox:
            section("Claims received", f"{waiting} waiting for your decision.")
            if not received:
                empty_state(
                    "No claims on your items",
                    "When someone claims an item you found, it appears here.",
                    icons.BOX,
                )
            for claim in _order(received):
                received_card(api, claim)
        with sent:
            section("My claims", "Items you said are yours.")
            if not mine and empty_state(
                "You have not claimed anything",
                "Found your item on the Browse page? Open it and send a claim.",
                icons.SEARCH,
                action="Browse items",
            ):
                routes.go(routes.BROWSE)
            for own in _order(mine):
                my_claim_card(own)
