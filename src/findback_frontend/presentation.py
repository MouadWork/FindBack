"""Display helpers with no Streamlit in them, so they are easy to test.

Nothing here decides access or changes data: it only turns API results into text.
"""

import base64
import datetime
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from html import escape
from typing import Any, Final

from findback_contracts.ai import (
    INFERENCE_BADGE_LABELS,
    DescribePhotoResponse,
    OwnershipQuestionsResponse,
)
from findback_contracts.detections import DetectedObject, DetectionResult
from findback_contracts.enums import (
    ClaimStatus,
    DetectionStatus,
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
    PHOTO_REGIONS_MAX,
    QUESTION_MAX,
    QUESTION_MIN,
    QUESTIONS_MAX,
    THUMBNAIL_PREFIXES,
    TITLE_MAX,
    TITLE_MIN,
)
from findback_contracts.matches import SimpleMatch
from findback_contracts.notifications import NotificationView
from findback_contracts.ops import DiagnosticsResponse
from findback_contracts.photos import Region
from findback_contracts.search import SearchIntentResponse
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

CONSENT_REQUIRED_TEXT: Final = (
    "This search is written in Arabic script. Tick “Allow cloud AI help for this search” "
    "to let the cloud AI read it, or write it in Latin letters."
)
KEYWORD_PARSER_LABEL: Final = "Read on the FindBack server by the keyword parser (no AI)"

ERROR_TEXT: Final[Mapping[str, str]] = {
    "consent_required": CONSENT_REQUIRED_TEXT,
    UNREACHABLE: "The FindBack server cannot be reached right now. Please try again in a moment.",
    BAD_RESPONSE: "The server sent an answer this app does not understand.",
    "unauthenticated": "Please sign in to continue.",
    "forbidden": "You are not allowed to do this.",
    "not_found": "This item does not exist or was removed.",
    "validation_failed": "Some fields are not valid. Please check the form.",
    "matching_unavailable": (
        "The AI check is unavailable on this server right now. "
        "\u201cCompare details (no AI)\u201d still works."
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


COLOUR_FILTER_NOTE: Final = (
    "Colour filter: {} (only items recorded in this colour are shown; change the search "
    "text or clear the filters to remove it)."
)


def smart_search_caption(intent: SearchIntentResponse) -> str:
    """Who read the search (approved badge wording) and the keywords it found.

    Plain text only: a model's keywords are never rendered as markup.
    """
    who = KEYWORD_PARSER_LABEL if intent.source is None else INFERENCE_BADGE_LABELS[intent.source]
    caption = f"Smart search: {who}."
    if intent.keywords:
        caption = f"Smart search: {who}. Matched keywords: {', '.join(intent.keywords)}"
    if intent.color:
        # The colour filters the list but has no control of its own on the page (found in
        # Chrome, 2026-12-17: "red keys" hid silver keys with a red keyring, unexplained).
        separator = " " if caption.endswith(".") else ". "
        caption += separator + COLOUR_FILTER_NOTE.format(intent.color)
    return caption


# --- describe approved photo (POST /photos/describe) --------------------------------------

DESCRIBED_FIELDS: Final[Mapping[str, tuple[str, int]]] = {
    "title": ("Title", TITLE_MAX),
    "color": ("Colour", COLOR_MAX),
    "description": ("Description", DESCRIPTION_MAX),
}


@dataclass(frozen=True)
class DescribedFields:
    """A photo description merged into the form without overwriting the user.

    ``filled``: the empty fields that get the suggestion. ``kept``: labels of fields the
    user had already written, left exactly as they were.
    """

    filled: dict[str, str]
    kept: list[str]


def fill_empty_fields(
    current: Mapping[str, str], suggestion: DescribePhotoResponse
) -> DescribedFields:
    """Only empty fields are filled; anything the user typed is never replaced."""
    filled: dict[str, str] = {}
    kept: list[str] = []
    for name, (label, limit) in DESCRIBED_FIELDS.items():
        suggested = str(getattr(suggestion, name)).strip()[:limit]
        if not suggested:
            continue
        if current.get(name, "").strip():
            kept.append(label)
        else:
            filled[name] = suggested
    return DescribedFields(filled=filled, kept=kept)


def described_caption(
    suggestion: DescribePhotoResponse,
    result: DescribedFields,
    focus: DetectedObject | None = None,
) -> str:
    """Fixed wording, enum labels and detector labels only: never the model's own text."""
    who = INFERENCE_BADGE_LABELS[suggestion.source]
    where = f"the selected {focus.label} in" if focus is not None else ""
    parts = [f"Suggested from {where} the approved photo. {who}.".replace("from  the", "from the")]
    if result.filled:
        names = ", ".join(DESCRIBED_FIELDS[name][0] for name in result.filled)
        parts.append(f"Filled in: {names}. Check them before publishing.")
    else:
        parts.append("No empty field to fill.")
    if result.kept:
        parts.append(f"Kept as you wrote them: {', '.join(result.kept)}.")
    withheld = [
        DESCRIBED_FIELDS[name][0] for name in suggestion.withheld_fields if name in DESCRIBED_FIELDS
    ]
    if withheld:
        parts.append(
            f"Left empty because the suggestion described a person: {', '.join(withheld)}. "
            "Please describe the object yourself."
        )
    if suggestion.brand.strip():
        parts.append("A brand was read from the photo and added to the description: check it.")
    if suggestion.confidence != "high":
        parts.append("Some details may be uncertain: check each one.")
    category = CATEGORY_LABELS[suggestion.category]
    if focus is not None and focus.category_hint is suggestion.category:
        parts.append(
            f"Suggested category: {category}, from the selected {focus.label}. "
            "Change it if it is wrong."
        )
    else:
        parts.append(f"Suggested category: {category} (an AI guess: please check it).")
    return " ".join(parts)


# --- user-defined redaction regions (decision D2) -----------------------------------------

PREVIEW_TYPES: Final = frozenset({"image/jpeg", "image/png"})


def region_problem(region: Region, width: int, height: int, count: int) -> str | None:
    """Why this blur area cannot be added, or None. ``count``: areas already chosen."""
    if count >= PHOTO_REGIONS_MAX:
        return f"At most {PHOTO_REGIONS_MAX} blur areas."
    if region.width < 1 or region.height < 1 or region.x < 0 or region.y < 0:
        return "Width and height must be at least 1."
    if region.x + region.width > width or region.y + region.height > height:
        return f"This area goes outside the photo ({width} by {height})."
    return None


def region_text(number: int, region: Region) -> str:
    return f"Area {number}: from ({region.x}, {region.y}), {region.width} by {region.height}"


def _percent(part: int, whole: int) -> str:
    return f"{100 * part / max(whole, 1):.3f}%"


DETECTION_CAPTION: Final = (
    "Found by local object detection on the server. A hint only: it can be wrong, it "
    "does not prove whose item this is, and nothing changes unless you choose to."
)
DETECTED_ITEM_CAPTION: Final = (
    "Found by local object detection on the published, blurred photo. A hint only: it can "
    "be wrong and is not proof of ownership."
)


def detection_lines(result: DetectionResult | None) -> list[str]:
    """``backpack (81%)`` for each object of an ``ok`` result, most confident first.

    Labels come from a fixed list the contract checks (lowercase words only); the
    percentage is the detector's own score, not a calibrated probability.
    """
    if result is None or result.status is not DetectionStatus.OK:
        return []
    found = sorted(result.objects, key=lambda o: -o.confidence)
    return [f"{o.label} ({round(o.confidence * 100)}%)" for o in found]


def ranked_objects(result: DetectionResult | None) -> list[DetectedObject]:
    """The objects of an ``ok`` result, most confident first (the order users see)."""
    if result is None or result.status is not DetectionStatus.OK:
        return []
    return sorted(result.objects, key=lambda o: -o.confidence)


def object_option(number: int, found: DetectedObject) -> str:
    """``2 · backpack (81%)``: the choice shown for one detected object."""
    return f"{number} · {found.label} ({round(found.confidence * 100)}%)"


def detection_outlines(
    result: DetectionResult | None, selected: DetectedObject | None = None
) -> str:
    """Detected objects as outlined, unblurred boxes for the live preview.

    Each box carries its number from :func:`ranked_objects`. With ``selected`` (the object
    the user is reporting) that box is drawn thick and orange and the others fade.
    """
    html = []
    for number, o in enumerate(ranked_objects(result), 1):
        chosen = selected is not None and o == selected
        if selected is None:
            line, tag = "outline:2px solid #2563eb", "#2563eb"
        elif chosen:
            line, tag = (
                "outline:3px solid #f59e0b;box-shadow:0 0 0 9999px rgba(15,23,42,.28)",
                ("#d97706"),
            )
        else:
            line, tag = "outline:2px dashed rgba(37,99,235,.55)", "rgba(37,99,235,.7)"
        html.append(
            f'<div class="{"fb-detected fb-selected" if chosen else "fb-detected"}" '
            'style="position:absolute;'
            f"left:{100 * o.box.x:.3f}%;top:{100 * o.box.y:.3f}%;"
            f"width:{100 * o.box.width:.3f}%;height:{100 * o.box.height:.3f}%;"
            f'{line};pointer-events:none" title="{escape(o.label)}">'
            '<span style="position:absolute;left:0;top:0;line-height:1.25;font:600 11px/1.25 '
            f"system-ui,sans-serif;color:#fff;background:{tag};padding:1px 5px;"
            f'border-radius:0 0 6px 0">{number} {escape(o.label)}</span></div>'
        )
    return "".join(html)


def preview_html(
    photo: bytes,
    content_type: str,
    width: int,
    height: int,
    regions: Sequence[Region],
    detection: DetectionResult | None = None,
    selected: DetectedObject | None = None,
) -> str:
    """The photo with every chosen area blurred by the browser: a live preview.

    Built for each run and drawn by the browser only. No preview image is ever made,
    kept in the session or saved: the published thumbnail is still blurred by the server.
    Detected objects, if any, are outlined (not blurred).
    """
    mime = content_type if content_type in PREVIEW_TYPES else "image/jpeg"
    data = base64.b64encode(photo).decode("ascii")
    boxes = "".join(
        '<div class="fb-blur-area" style="position:absolute;'
        f"left:{_percent(r.x, width)};top:{_percent(r.y, height)};"
        f"width:{_percent(r.width, width)};height:{_percent(r.height, height)};"
        "backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);"
        'background:rgba(15,23,42,.35);outline:2px dashed #fff"></div>'
        for r in regions
    )
    return (
        '<div class="fb-preview" style="position:relative;display:inline-block;'
        'max-width:100%;line-height:0">'
        f'<img src="data:{mime};base64,{data}" alt="Live preview (not stored)" '
        'style="display:block;max-width:100%;width:320px">'
        f"{boxes}{detection_outlines(detection, selected)}</div>"
    )


@dataclass(frozen=True)
class DiagnosticLine:
    """One row of the diagnostics page. Fixed wording only: nothing from the server."""

    title: str
    text: str
    status: str
    problem: bool


_PROVIDER_TEXT: Final[Mapping[ProviderStatus, tuple[str, bool]]] = {
    ProviderStatus.OFF: ("Not configured on this server.", False),
    ProviderStatus.AVAILABLE: ("Set up and ready. This check never runs a model.", False),
    ProviderStatus.UNAVAILABLE: (
        "Configured, but not ready: the AI service is not running, does not have the "
        "configured model, or could not be set up.",
        True,
    ),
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


# --- simple attribute match (GET /items/{id}/matches/simple) ------------------------------


def _days(count: int) -> str:
    return f"{count} day" if count == 1 else f"{count} days"


def simple_match_lines(match: SimpleMatch) -> tuple[list[str], list[str]]:
    """What agrees and what differs, in plain words, exactly as the server compared it.

    A detail the server could not compare (``None``) is left out of both lists.
    """
    agrees: list[str] = []
    differs: list[str] = []
    (agrees if match.same_category else differs).append(
        "Same category" if match.same_category else "Different category"
    )
    if match.shared_words:
        agrees.append(f"Both mention: {', '.join(match.shared_words)}")
    if match.same_color is not None:
        (agrees if match.same_color else differs).append(
            "Same colour" if match.same_color else "Different colour"
        )
    if match.same_campus_area is not None:
        (agrees if match.same_campus_area else differs).append(
            "Same campus area" if match.same_campus_area else "Different campus area"
        )
    days = match.days_after_loss
    if days is not None:
        if days == 0:
            when = "Found on the day it was lost"
        elif days > 0:
            when = f"Found {_days(days)} after it was lost"
        else:
            when = f"Dated {_days(-days)} before the loss"
        (agrees if match.dates_fit else differs).append(when)
    if match.shared_objects:
        agrees.append(f"Both photos show: {', '.join(match.shared_objects)}")
    return agrees, differs
