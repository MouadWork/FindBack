"""How a page offers an AI feature, from what the server says it can do now.

People should not have to know which AI runs where. The server answers yes or no per
feature (``GET /ai/features``) and each page offers only what works:

* ``CLOUD``: only the cloud AI can answer. The button itself says that it uses Google
  Gemini and what is sent; pressing it is the consent, for that one request.
* ``SERVER``: only the server's own AI. Nothing leaves the server, so nothing is asked.
* ``CHOICE``: both exist (or the server did not say): the server's AI is used, and a box,
  unticked again after each request, allows the cloud to help.
* ``LIMIT``: today's cloud allowance is used up. ``OFF``: no AI for this feature. The page
  says so and the feature's other way of working stays.
"""

import time
from enum import StrEnum
from typing import Final

import streamlit as st

from findback_contracts.ai import AiFeaturesResponse
from findback_frontend.api_client import ApiError, FindBackApi

_STATE: Final = "ai-features"  # (monotonic time, AiFeaturesResponse | None)
FRESH_SECONDS: Final = 60.0

GEMINI_TERMS: Final = (
    "Google may use what a free Gemini plan receives to improve its products, so never "
    "include private details."
)
LIMIT_TEXT: Final = (
    "Today's free AI allowance is used up. It starts again tomorrow; everything else on this "
    "page works as usual."
)


class AiHelp(StrEnum):
    CLOUD = "cloud"
    SERVER = "server"
    CHOICE = "choice"
    LIMIT = "limit"
    OFF = "off"


def features(api: FindBackApi) -> AiFeaturesResponse | None:
    """What the server can do, asked at most once a minute; ``None`` if it did not say."""
    saved = st.session_state.get(_STATE)
    if isinstance(saved, tuple) and time.monotonic() - saved[0] < FRESH_SECONDS:
        known: AiFeaturesResponse | None = saved[1]
        return known
    try:
        found: AiFeaturesResponse | None = api.ai_features()
    except ApiError:
        found = None
    st.session_state[_STATE] = (time.monotonic(), found)
    return found


def ai_help(api: FindBackApi, *, photo: bool = False) -> AiHelp:
    """How to offer a text feature, or with ``photo`` one that reads a picture."""
    known = features(api)
    if known is None:
        return AiHelp.CHOICE
    server = known.server_photo_ai if photo else known.server_text_ai
    cloud = known.cloud_ai and not known.cloud_limit_reached
    if server:
        return AiHelp.CHOICE if cloud else AiHelp.SERVER
    if cloud:
        return AiHelp.CLOUD
    return AiHelp.LIMIT if known.cloud_ai else AiHelp.OFF


def forget_features() -> None:
    """Ask again on the next run (an AI call has just failed)."""
    st.session_state.pop(_STATE, None)
