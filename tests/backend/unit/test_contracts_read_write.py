"""Strict write models, lenient read models, camelCase JSON and private-field separation."""

from typing import Any

import pytest
from pydantic import ValidationError

from findback_contracts.auth import MeResponse
from findback_contracts.chats import ChatView, MessageCreateRequest, MessageListResponse
from findback_contracts.claims import ClaimView, FinderClaimView
from findback_contracts.common import CreatedResponse
from findback_contracts.enums import ItemCategory, ItemStatus, ItemType, NotificationType
from findback_contracts.errors import ErrorCode, ErrorResponse
from findback_contracts.items import ItemCreateRequest, ItemPublic
from findback_contracts.notifications import NotificationView
from findback_contracts.search import ItemSearchFilters

ITEM_CREATE: dict[str, Any] = {
    "type": "found",
    "title": "Blue bag",
    "category": "bags",
    "color": "blue",
    "description": "Left near the gym.",
    "campusArea": "Gym",
    "date": "2026-11-27",
}
STORED_ITEM: dict[str, Any] = {
    "id": "item1",
    "ownerUid": "uid-secret-owner",
    "ownerName": "Amine",
    "type": "found",
    "title": "Blue bag",
    "category": "bags",
    "color": "blue",
    "description": "Left near the gym.",
    "campusArea": "Gym",
    "date": "2026-11-27",
    "status": "active",
    "questions": ["What is inside?"],
    "createdAt": 1000,
    "updatedAt": 2000,
}


# --- Write models ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "field",
    ["ownerUid", "ownerName", "status", "createdAt", "updatedAt", "id", "isAdmin"],
)
def test_clients_cannot_send_server_controlled_or_unknown_fields(field: str) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ItemCreateRequest.model_validate({**ITEM_CREATE, field: "x"})


def test_write_models_accept_camel_case_and_python_names() -> None:
    by_alias = ItemCreateRequest.model_validate(ITEM_CREATE)
    by_name = ItemCreateRequest.model_validate(
        {**{k: v for k, v in ITEM_CREATE.items() if k != "campusArea"}, "campus_area": "Gym"}
    )
    assert by_alias == by_name
    assert by_alias.campus_area == "Gym"
    assert "campusArea" in by_alias.model_dump()  # JSON output is camelCase


def test_write_models_are_immutable() -> None:
    request = MessageCreateRequest.model_validate({"text": "hi"})
    with pytest.raises(ValidationError):
        request.text = "changed"  # type: ignore[misc]


def test_search_filters_are_strict() -> None:
    with pytest.raises(ValidationError):
        ItemSearchFilters.model_validate({"sortBy": "date"})
    with pytest.raises(ValidationError):
        ItemSearchFilters.model_validate({"status": "deleted"})


# --- Read models ----------------------------------------------------------------------------


def test_public_item_never_contains_the_owner_uid() -> None:
    item = ItemPublic.model_validate(STORED_ITEM)
    dumped = item.model_dump()
    assert "ownerUid" not in dumped
    assert "uid-secret-owner" not in item.model_dump_json()
    assert dumped["ownerName"] == "Amine"


def test_public_item_never_contains_secret_notes() -> None:
    item = ItemPublic.model_validate({**STORED_ITEM, "expectedDetails": "red sticker inside"})
    assert "red sticker inside" not in item.model_dump_json()


def test_read_models_ignore_extra_fields_and_fill_defaults() -> None:
    old = {"id": "item2", "type": "lost", "legacyField": 1}
    item = ItemPublic.model_validate(old)
    assert item.questions == []
    assert item.thumbnail_data_url is None
    assert item.status is ItemStatus.ACTIVE
    assert item.category is ItemCategory.OTHER
    assert (item.title, item.created_at) == ("", 0)


def test_read_models_do_not_apply_write_limits() -> None:
    # C10: older stored data that breaks the stricter write rules stays readable.
    long = {**STORED_ITEM, "title": "t" * 500, "date": "27/11/2026", "questions": ["?"] * 9}
    item = ItemPublic.model_validate(long)
    assert len(item.title) == 500
    assert item.type is ItemType.FOUND


def test_read_model_lists_are_not_shared_between_instances() -> None:
    first = ItemPublic.model_validate({"id": "a", "type": "lost"})
    second = ItemPublic.model_validate({"id": "b", "type": "lost"})
    assert first.questions is not second.questions


def test_claim_views_show_secret_notes_only_to_the_finder() -> None:
    stored = {"id": "c1", "itemId": "i1", "answers": ["red"], "expectedDetails": "red sticker"}
    assert "red sticker" not in ClaimView.model_validate(stored).model_dump_json()
    assert FinderClaimView.model_validate(stored).expected_details == "red sticker"


def test_notifications_carry_no_private_content() -> None:
    stored = {
        "id": "claim_received__i1_u2",
        "recipientUid": "u1",
        "type": "claim_received",
        "refType": "claim",
        "refId": "i1_u2",
        "itemTitle": "Blue bag",
        "answers": ["red"],
        "expectedDetails": "red sticker",
        "text": "my phone is 0600000000",
        "claimantName": "Mouad",
        "createdAt": 1,
        "updatedAt": 2,
    }
    view = NotificationView.model_validate(stored)
    assert view.type is NotificationType.CLAIM_RECEIVED
    assert set(view.model_dump()) == {
        "id",
        "type",
        "refType",
        "refId",
        "itemTitle",
        "createdAt",
        "updatedAt",
        "read",
    }


def test_chat_and_other_read_models_use_camel_case() -> None:
    chat = ChatView.model_validate({"id": "c1", "blockedBy": "u1", "finderUid": "u2"})
    assert chat.model_dump()["blockedBy"] == "u1"
    assert MeResponse(uid="u1", display_name="Amine").model_dump() == {
        "uid": "u1",
        "displayName": "Amine",
    }
    assert CreatedResponse(id="x").model_dump_json() == '{"id":"x"}'


def test_error_response_format() -> None:
    error = ErrorResponse(code=ErrorCode.CLAIM_EXISTS, message="Already claimed", request_id="r1")
    assert error.model_dump(mode="json") == {
        "code": "claim_exists",
        "message": "Already claimed",
        "requestId": "r1",
    }
    unknown = ErrorResponse.model_validate({"code": "new_code", "message": "m"})
    assert (unknown.code, unknown.request_id) == ("new_code", "")


def test_message_list_response_paging_fields() -> None:
    """Additive fields (pagination review): camelCase out, defaults when absent."""
    response = MessageListResponse(messages=[], next_cursor="5:m1", overlap_truncated=True)
    assert response.model_dump(mode="json") == {
        "messages": [],
        "nextCursor": "5:m1",
        "overlapTruncated": True,
    }
    older = MessageListResponse.model_validate({"messages": []})
    assert (older.next_cursor, older.overlap_truncated) == (None, False)
