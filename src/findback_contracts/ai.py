"""AI contracts: result metadata, badge labels and AI endpoint bodies.

Badge wording follows architecture section 8.2, which replaces the original
"Processed on your device" claims (decision P2-2: the table lives here so the
frontend can use it).
"""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Annotated, Final, Literal

from pydantic import Field, StrictBool, StringConstraints

from findback_contracts import limits
from findback_contracts.common import ReadModel, WriteModel
from findback_contracts.detections import DetectionBox
from findback_contracts.enums import InferenceSource, ItemCategory, RiskLevel
from findback_contracts.items import Thumbnail, Title

INFERENCE_SOURCE_UNAVAILABLE_LABEL: Final = "Inference source unavailable"

INFERENCE_BADGE_LABELS: Final[Mapping[InferenceSource | None, str]] = MappingProxyType(
    {
        InferenceSource.LOCAL_SERVER: "Processed on the FindBack server (local AI)",
        InferenceSource.CLOUD_GEMINI: "Processed in the cloud by Google Gemini",
        None: INFERENCE_SOURCE_UNAVAILABLE_LABEL,
    }
)


class AIResult(ReadModel):
    """Metadata every AI result carries: where it ran, which model, how long it took."""

    source: InferenceSource | None = None
    model: str | None = None
    latency_ms: int | None = None


class AiFeaturesResponse(ReadModel):
    """``GET /ai/features``: what this server can do now, so pages offer only what works.

    ``server_*``: the server's own AI (nothing leaves the server). ``cloud_ai``: Google
    Gemini, used only when a user asks for it. ``cloud_limit_reached``: today's allowance
    is used up. ``detection``: local object detection. No configuration detail is given.
    """

    server_text_ai: bool = False
    server_photo_ai: bool = False
    cloud_ai: bool = False
    cloud_limit_reached: bool = False
    detection: bool = False


class OwnershipQuestionsRequest(WriteModel):
    """``POST /ai/ownership-questions``. The original needs only a title to suggest questions.

    ``cloud_consent``: the user lets this title and description, which the post will show
    publicly, go to the cloud AI if the server's own AI cannot answer.
    """

    title: Title
    description: Annotated[str, StringConstraints(max_length=limits.DESCRIPTION_MAX)] = ""
    cloud_consent: StrictBool = False


class OwnershipQuestionsResponse(AIResult):
    """Suggested questions. ``source`` is None when static templates were used."""

    questions: list[str] = Field(default_factory=list)


DetectedLabel = Annotated[
    str,
    StringConstraints(
        min_length=1, max_length=limits.DETECTION_LABEL_MAX, pattern=r"^[a-z]+( [a-z]+)*$"
    ),
]


class DescribeFocus(WriteModel):
    """The object the user chose to report: a detected one, or a box they drew themselves.

    ``box`` is in fractions of the photo, so it fits the approved thumbnail too. ``label``
    is ``None`` for a hand-drawn box. The server accepts only labels of its own detector,
    never ``person``, and crops the approved thumbnail to the box: the AI then sees that
    object and nothing new.
    """

    label: DetectedLabel | None = None
    box: DetectionBox


class DescribePhotoRequest(WriteModel):
    """``POST /photos/describe``: an approved thumbnail and its approval token.

    ``cloud_consent``: the user allows this one thumbnail to be sent to the cloud AI if the
    server's own AI cannot answer (owner decision Q7, option b). Only a JSON ``true``.
    """

    thumbnail_data_url: Thumbnail
    approval_token: str
    cloud_consent: StrictBool = False
    focus: DescribeFocus | None = None


class DescribePhotoResponse(AIResult):
    """``withheld_fields``: ``title`` and/or ``description`` when the AI's text for them
    named a person. That text is dropped and the field left empty for the user: a
    suggestion becomes public post text and must describe the object only.
    """

    title: str = ""
    category: ItemCategory = ItemCategory.OTHER
    color: str = ""
    description: str = ""
    brand: str = ""  # only a brand or name printed on the object and readable; else empty
    # high: the object is clearly visible; low: unclear, so the page fills nothing in.
    confidence: Literal["high", "medium", "low"] = "medium"
    withheld_fields: list[str] = Field(default_factory=list)


class ScamCheckRequest(WriteModel):
    """Optional body of ``POST /chats/{id}/scam-check``.

    ``cloud_consent``: the user lets the other person's latest messages go to the cloud AI
    for this check if the server's own AI cannot answer, with e-mail addresses, links and
    numbers removed first.
    """

    cloud_consent: StrictBool = False


class ScamCheckResponse(AIResult):
    """``POST /chats/{id}/scam-check``.

    ``risk_level`` is None when no AI answered and the server's fixed rules found nothing:
    only the static tip in ``advice`` applies, and a client must not show the chat as safe.
    A warning with no ``source`` comes from those rules, without any AI.
    """

    is_suspicious: bool = False
    risk_level: RiskLevel | None = None
    reasons: list[str] = Field(default_factory=list)
    advice: str = ""
