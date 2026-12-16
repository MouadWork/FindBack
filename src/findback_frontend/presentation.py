"""Display helpers with no Streamlit in them, so they are easy to test.

Nothing here decides access or changes data: it only turns API results into text.
"""

import datetime
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from findback_contracts.ai import INFERENCE_BADGE_LABELS, OwnershipQuestionsResponse
from findback_contracts.enums import (
    ClaimStatus,
    DetectorStatus,
    FirestoreStatus,
    ItemCategory,
    ItemStatus,
    ItemType,
    NotificationType,
    ProviderStatus,
)
from findback_contracts.items import ItemCreateRequest, ItemPublic, ItemUpdateRequest
from findback_contracts.limits import (
    ANSWER_MAX,
    CAMPUS_AREA_MAX,
    CAMPUS_AREA_MIN,
    COLOR_MAX,
    DESCRIPTION_MAX,
    DESCRIPTION_MIN,
    ITEMS_LIST_MAX,
    QUESTION_MAX,
    QUESTION_MIN,
    QUESTIONS_MAX,
    THUMBNAIL_PREFIXES,
    TITLE_MAX,
    TITLE_MIN,
)
from findback_contracts.notifications import NotificationView
from findback_contracts.ops import DiagnosticsResponse
from findback_frontend.api_client import BAD_RESPONSE, UNREACHABLE, ApiError

CATEGORY_LABELS: Final[Mapping[ItemCategory, str]] = {
    ItemCategory.ELECTRONICS: "💻 Electronics",
    ItemCategory.KEYS: "🔑 Keys",
    ItemCategory.BAGS: "🎒 Bags",
    ItemCategory.CLOTHING: "🧥 Clothing",
    ItemCategory.BOOKS: "📚 Books",
    ItemCategory.ACCESSORIES: "⌚ Accessories",
    ItemCategory.SPORTS: "⚽ Sports",
    ItemCategory.OTHER: "📦 Other",
}
TYPE_LABELS: Final[Mapping[ItemType, str]] = {ItemType.LOST: "Lost", ItemType.FOUND: "Found"}
STATUS_LABELS: Final[Mapping[ItemStatus, str]] = {
    ItemStatus.ACTIVE: "Open",
    ItemStatus.RETURNED: "Returned",
}
CLAIM_STATUS_LABELS: Final[Mapping[ClaimStatus, str]] = {
    ClaimStatus.PENDING: "Waiting for the finder",
    ClaimStatus.ACCEPTED: "Accepted",
    ClaimStatus.REJECTED: "Not accepted",
}

FIELD_LABELS: Final[Mapping[str, str]] = {
    "title": "Title",
    "category": "Category",
    "color": "Colour",
    "description": "Description",
    "campusArea": "Campus area",
    "date": "Date",
    "type": "Lost or found",
    "questions": "Ownership questions",
}
FIELD_HINTS: Final[Mapping[str, str]] = {
    "title": f"use {TITLE_MIN} to {TITLE_MAX} characters",
    "color": f"use 1 to {COLOR_MAX} characters",
    "description": f"use {DESCRIPTION_MIN} to {DESCRIPTION_MAX} characters",
    "campusArea": f"use {CAMPUS_AREA_MIN} to {CAMPUS_AREA_MAX} characters",
    "date": "pick a real date",
    "questions": (
        f"at most {QUESTIONS_MAX}, one per line, each {QUESTION_MIN} to {QUESTION_MAX} characters"
    ),
}

ERROR_TEXT: Final[Mapping[str, str]] = {
    UNREACHABLE: "The FindBack server cannot be reached. Start the backend and try again.",
    BAD_RESPONSE: "The server sent an answer this app does not understand.",
    "unauthenticated": "Please sign in to continue.",
    "forbidden": "You are not allowed to do this.",
    "not_found": "This item does not exist or was removed.",
    "validation_failed": "Some fields are not valid. Please check the form.",
    "matching_unavailable": (
        "Matching needs an AI provider, and none is connected on this server yet."
    ),
    "rate_limited": "Too many requests in a short time. Please wait a minute.",
    "id_or_card_blocked": "Photos of ID documents or bank cards cannot be published.",
    "thumbnail_not_approved": "The photo must be reviewed and approved again.",
    "photo_check_invalid": "The photo check expired. Please upload the photo again.",
    "invalid_image": "This file is not a supported image (JPEG or PNG).",
    "payload_too_large": "This file is too large.",
    "temporarily_unavailable": "A service is temporarily unavailable. Please try again.",
    "claim_exists": "You have already claimed this item.",
    "invalid_state": "This is no longer possible: it has changed meanwhile. Refresh the page.",
    "idempotency_key_reused": "This request was already sent with other details. Try again.",
    "invalid_request": "The server refused this request. Refresh the page and try again.",
}


def error_text(error: ApiError) -> str:
    """A friendly sentence. Unknown codes use the backend's own safe message."""
    known = ERROR_TEXT.get(error.code)
    if known is not None:
        return known
    return error.message or "Something went wrong. Please try again."


@dataclass(frozen=True)
class Stats:
    lost_open: int
    found_open: int
    returned: int
    total: int
    capped: bool  # the API returns at most the newest ITEMS_LIST_MAX posts


def stats_of(items: Sequence[ItemPublic]) -> Stats:
    """Counts over the posts the API returned (all types, all statuses)."""

    def count(item_type: ItemType | None, status: ItemStatus) -> int:
        return sum(
            1
            for item in items
            if item.status is status and (item_type is None or item.type is item_type)
        )

    return Stats(
        lost_open=count(ItemType.LOST, ItemStatus.ACTIVE),
        found_open=count(ItemType.FOUND, ItemStatus.ACTIVE),
        returned=count(None, ItemStatus.RETURNED),
        total=len(items),
        capped=len(items) >= ITEMS_LIST_MAX,
    )


def safe_thumbnail(url: str | None) -> str | None:
    """Only image data URLs of the approved kinds are ever shown."""
    if url is not None and url.startswith(THUMBNAIL_PREFIXES):
        return url
    return None


def posted_on(created_at_ms: int) -> str:
    if created_at_ms <= 0:
        return ""
    moment = datetime.datetime.fromtimestamp(created_at_ms / 1000, tz=datetime.UTC)
    return moment.strftime("%d %b %Y")


def nice_date(value: str) -> str:
    try:
        return datetime.date.fromisoformat(value).strftime("%d %b %Y")
    except ValueError:
        return value


def short(text: str, limit: int = 140) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def validation_messages(errors: Iterable[Mapping[str, Any]]) -> list[str]:
    """Pydantic error entries turned into one friendly line per field."""
    messages: list[str] = []
    seen: set[str] = set()
    for error in errors:
        location = error.get("loc") or ("form",)
        field = str(location[0])
        if field in seen:
            continue
        seen.add(field)
        label = FIELD_LABELS.get(field, "Form")
        hint = FIELD_HINTS.get(field, str(error.get("msg", "is not valid")))
        messages.append(f"{label}: {hint}.")
    return messages


def build_report(fields: Mapping[str, Any]) -> tuple[ItemCreateRequest | None, list[str]]:
    """Validate the form with the shared contract, so the rules are the backend's own."""
    try:
        return ItemCreateRequest.model_validate(fields), []
    except ValueError as invalid:
        errors = getattr(invalid, "errors", None)
        entries = errors() if callable(errors) else []
        return None, validation_messages(entries) or ["Some fields are not valid."]


def build_update(
    item: ItemPublic, fields: Mapping[str, Any]
) -> tuple[ItemUpdateRequest | None, list[str]]:
    """A full replace of ``item`` with the edited fields, validated by the shared contract.

    The thumbnail is left out, so the backend keeps the stored one.
    """
    values = {"category": item.category, "status": item.status} | dict(fields)
    try:
        return ItemUpdateRequest.model_validate(values), []
    except ValueError as invalid:
        errors = getattr(invalid, "errors", None)
        entries = errors() if callable(errors) else []
        return None, validation_messages(entries) or ["Some fields are not valid."]


def returned_update(item: ItemPublic) -> ItemUpdateRequest:
    """The same item, marked returned (the backend refuses to reopen it later)."""
    return ItemUpdateRequest(
        title=item.title,
        category=item.category,
        color=item.color,
        description=item.description,
        campus_area=item.campus_area,
        date=item.date,
        questions=item.questions,
        status=ItemStatus.RETURNED,
    )


def iso_day(value: object, fallback: str) -> str:
    """A date widget's value as ``YYYY-MM-DD`` (the fallback if it holds no single date)."""
    return value.isoformat() if isinstance(value, datetime.date) else fallback


def question_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def merge_questions(current: Sequence[str], suggested: Sequence[str]) -> list[str]:
    """The user's questions first, then new suggestions, without repeats, at most QUESTIONS_MAX."""
    merged: list[str] = []
    seen: set[str] = set()
    for question in [*current, *suggested]:
        text = question.strip()
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            merged.append(text)
    return merged[:QUESTIONS_MAX]


def suggestion_caption(result: OwnershipQuestionsResponse) -> str:
    """Where the suggestions come from, in the approved badge wording (section 8.2)."""
    if result.source is None:
        return "Example questions (no AI answered). Adapt them to your item."
    return f"{INFERENCE_BADGE_LABELS[result.source]}. Check that each one fits your item."


@dataclass(frozen=True)
class DiagnosticLine:
    """One row of the diagnostics page. Fixed wording only: nothing from the server."""

    title: str
    text: str
    status: str
    problem: bool


_PROVIDER_TEXT: Final[Mapping[ProviderStatus, tuple[str, bool]]] = {
    ProviderStatus.OFF: ("Not configured on this server.", False),
    ProviderStatus.AVAILABLE: ("Set up and ready. This check never calls it.", False),
    ProviderStatus.UNAVAILABLE: ("Configured, but the server could not set it up.", True),
}


def _provider_line(title: str, status: ProviderStatus) -> DiagnosticLine:
    text, problem = _PROVIDER_TEXT[status]
    return DiagnosticLine(title, text, status.value.capitalize(), problem)


def diagnostic_lines(report: DiagnosticsResponse) -> list[DiagnosticLine]:
    reachable = report.firestore is FirestoreStatus.REACHABLE
    detector = report.detection is DetectorStatus.AVAILABLE
    return [
        DiagnosticLine("Backend", "The FindBack API answered this check.", "OK", False),
        DiagnosticLine(
            "Firestore",
            "One short read succeeded."
            if reachable
            else "The database could not be read. Is the Firestore emulator running?",
            report.firestore.value.capitalize(),
            not reachable,
        ),
        _provider_line("Local AI", report.local_ai),
        _provider_line("Cloud AI (Gemini)", report.cloud_ai),
        DiagnosticLine(
            "Object detection",
            "A verified model is set up. This check never runs it."
            if detector
            else "No verified detection model can run on this server.",
            report.detection.value.capitalize(),
            False,  # expected until a model is approved (architecture section 8.6)
        ),
    ]


def claim_blocker(
    item: ItemPublic, *, signed_in: bool, own_ids: set[str], claimed_ids: set[str]
) -> str | None:
    """Why this user cannot claim the item, or None. The backend checks it again."""
    if item.type is not ItemType.FOUND:
        return "Only found items can be claimed."
    if item.status is not ItemStatus.ACTIVE:
        return "This item has already been returned to its owner."
    if not signed_in:
        return "Sign in to claim this item."
    if item.id in own_ids:
        return "This is your own post."
    if item.id in claimed_ids:
        return "You have already claimed this item. Follow it on the Claims page."
    return None


def answer_problems(questions: Sequence[str], answers: Sequence[str]) -> list[str]:
    """Every question needs an answer of 1 to ANSWER_MAX characters."""
    problems: list[str] = []
    for number, (question, answer) in enumerate(zip(questions, answers, strict=True), start=1):
        text = answer.strip()
        if not text:
            problems.append(f"Question {number}: please answer “{short(question, 60)}”.")
        elif len(text) > ANSWER_MAX:
            problems.append(f"Question {number}: use at most {ANSWER_MAX} characters.")
    return problems


NOTIFICATION_TEXT: Final[Mapping[NotificationType, str]] = {
    NotificationType.CLAIM_RECEIVED: "Someone claimed your found item “{title}”.",
    NotificationType.CLAIM_ACCEPTED: "Your claim on “{title}” was accepted. A chat is open.",
    NotificationType.CLAIM_REJECTED: "Your claim on “{title}” was not accepted.",
    NotificationType.NEW_MESSAGE: "New message about “{title}”.",
    NotificationType.CHAT_BLOCKED: "The chat about “{title}” was blocked.",
    NotificationType.ITEM_RETURNED: "“{title}” was marked as returned. The chat is closed.",
}


def notification_text(notification: NotificationView) -> str:
    """One plain sentence. The title is user text: show it with ``st.text``, never as HTML."""
    title = short(notification.item_title, 80) or "an item"
    return NOTIFICATION_TEXT[notification.type].format(title=title)
