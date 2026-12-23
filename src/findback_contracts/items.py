"""Item contracts (architecture section 7.1, items area).

Write models apply the original ``firestore.rules`` limits plus D5 (questions) and
P2-4 (a real ``YYYY-MM-DD`` date). The server sets the owner, status on creation and
all timestamps, so clients never send them.

The public item view leaves out ``ownerUid`` (decision P2-6): the server performs
every ownership check, so clients don't need it, and it would let anyone link all
of one user's posts together.
"""

import datetime
import re
from typing import Annotated, Self

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from findback_contracts import limits
from findback_contracts.common import ReadModel, WriteModel
from findback_contracts.detections import DetectionBox, DetectionResult
from findback_contracts.enums import ItemCategory, ItemStatus, ItemType

_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

Title = Annotated[str, StringConstraints(min_length=limits.TITLE_MIN, max_length=limits.TITLE_MAX)]
Color = Annotated[str, StringConstraints(min_length=limits.COLOR_MIN, max_length=limits.COLOR_MAX)]
Description = Annotated[
    str, StringConstraints(min_length=limits.DESCRIPTION_MIN, max_length=limits.DESCRIPTION_MAX)
]
CampusArea = Annotated[
    str, StringConstraints(min_length=limits.CAMPUS_AREA_MIN, max_length=limits.CAMPUS_AREA_MAX)
]
Question = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=limits.QUESTION_MIN, max_length=limits.QUESTION_MAX
    ),
]
Questions = Annotated[list[Question], Field(max_length=limits.QUESTIONS_MAX)]
SecretText = Annotated[str, StringConstraints(max_length=limits.SECRET_MAX)]


def validate_item_date(value: str) -> str:
    """Accept only a real calendar date written exactly as ``YYYY-MM-DD`` (P2-4)."""
    if len(value) != limits.DATE_LENGTH or not _ISO_DATE.fullmatch(value):
        raise ValueError("date must be written as YYYY-MM-DD")
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        raise ValueError("date must be a real calendar date") from None
    return value


def validate_thumbnail(value: str) -> str:
    """A JPEG or PNG data URL of at most 350,000 characters (original rules)."""
    if len(value) > limits.THUMBNAIL_MAX_CHARS:
        raise ValueError(f"thumbnail must be at most {limits.THUMBNAIL_MAX_CHARS} characters")
    if not value.startswith(limits.THUMBNAIL_PREFIXES):
        raise ValueError("thumbnail must be a JPEG or PNG data URL")
    return value


ItemDate = Annotated[str, AfterValidator(validate_item_date)]
Thumbnail = Annotated[str, AfterValidator(validate_thumbnail)]


ObjectLabel = Annotated[
    str,
    StringConstraints(
        min_length=1, max_length=limits.DETECTION_LABEL_MAX, pattern=r"^[a-z]+( [a-z]+)*$"
    ),
]


class ChosenObject(WriteModel):
    """The object on the photo that the user reports: a detected one, or a box they drew.

    ``box`` is in fractions of the photo, so it fits the approved thumbnail too. ``label``
    is ``None`` for a hand-drawn box. The server accepts only labels of its own detector,
    never ``person``. It is the user's choice, never a detection: ``/photos/describe`` crops
    the approved thumbnail to it, and an item page outlines it.
    """

    label: ObjectLabel | None = None
    box: DetectionBox


class ChosenObjectView(ReadModel):
    """The owner's choice as everybody may see it: which part of the photo is the item."""

    label: ObjectLabel | None = None
    box: DetectionBox


class _ItemContent(WriteModel):
    """Fields a client may set on create and on a full replace."""

    title: Title
    category: ItemCategory
    color: Color
    description: Description
    campus_area: CampusArea
    date: ItemDate
    questions: Questions = Field(default_factory=list)
    thumbnail_data_url: Thumbnail | None = None
    approval_token: str | None = None
    # The one object of the photo this post is about. ``None``: the photo as a whole.
    chosen_object: ChosenObject | None = None

    @model_validator(mode="after")
    def _choice_needs_a_photo(self) -> Self:
        if self.chosen_object is not None and self.thumbnail_data_url is None:
            raise ValueError("chosenObject needs a thumbnailDataUrl")
        return self

    @model_validator(mode="after")
    def _thumbnail_needs_approval(self) -> Self:
        # Architecture section 8.4: a thumbnail is accepted only with its approval token.
        if (self.thumbnail_data_url is None) != (self.approval_token is None):
            raise ValueError("thumbnailDataUrl and approvalToken must be sent together")
        return self


class ItemCreateRequest(_ItemContent):
    """``POST /items``: creates the item and, when needed, its private secret."""

    type: ItemType
    expected_details: SecretText = ""


class ItemUpdateRequest(_ItemContent):
    """``PUT /items/{id}``: full replace. Type, owner and creation time cannot change."""

    status: ItemStatus


class ItemPublic(ReadModel):
    """An item as anyone may see it. Never contains the owner's uid or the secret."""

    id: str
    owner_name: str = ""
    type: ItemType
    title: str = ""
    category: ItemCategory = ItemCategory.OTHER
    color: str = ""
    description: str = ""
    campus_area: str = ""
    date: str = ""
    status: ItemStatus = ItemStatus.ACTIVE
    questions: list[str] = Field(default_factory=list)
    thumbnail_data_url: str | None = None
    # The object the owner chose on the photo; the item page outlines only this one.
    chosen_object: ChosenObjectView | None = None
    # The server's own detection of that chosen object on the approved thumbnail (section
    # 8.6): a hint for matching, never proof. ``None`` when nothing was chosen or it was not
    # found again. Other objects on the photo are never kept or shown.
    detection: DetectionResult | None = None
    created_at: int = 0
    updated_at: int = 0


class ItemListResponse(ReadModel):
    items: list[ItemPublic] = Field(default_factory=list)
