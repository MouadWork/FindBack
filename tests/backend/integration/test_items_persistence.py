"""Item service against the emulator: create, read, replace, delete, secrets, search."""

from typing import Any

import pytest

from findback_backend.domain.actor import Actor
from findback_backend.policies.decision import DenyReason
from findback_backend.repositories.claims import ClaimRepository
from findback_backend.repositories.items import ItemRepository
from findback_backend.repositories.secrets import SecretRepository
from findback_backend.services.errors import ServiceError
from findback_contracts.enums import ItemStatus, ItemType
from findback_contracts.errors import ErrorCode
from findback_contracts.items import ItemUpdateRequest
from findback_contracts.search import ItemSearchFilters
from findback_contracts.secrets import ItemSecretUpdateRequest
from tests.backend.integration._flows import (
    ATTACKER,
    CLAIMANT,
    FINDER,
    accepted_chat,
    found_item,
    item_request,
    key,
)
from tests.backend.integration.conftest import Services

pytestmark = pytest.mark.integration

THUMB = "data:image/jpeg;base64,AAAA"


def _update(**changes: object) -> ItemUpdateRequest:
    data: dict[str, object] = {
        "title": "Black Earbuds Case (updated)",
        "category": "electronics",
        "color": "black",
        "description": "Found near the main science library steps.",
        "campusArea": "Science Library",
        "date": "2026-11-29",
        "questions": ["What sticker is inside the lid?"],
        "status": "active",
    }
    data.update(changes)
    return ItemUpdateRequest.model_validate(data)


def test_create_found_item_stores_item_and_secret(svc: Services) -> None:
    result = svc.items.create(FINDER, item_request(), key())
    assert result.status_code == 201
    assert not result.replayed
    item = ItemRepository(svc.client).get(result.response.id)
    assert item is not None
    assert (item.owner_uid, item.owner_name, item.status) == (
        FINDER.uid,
        "Amine",
        ItemStatus.ACTIVE,
    )
    assert item.created_at == item.updated_at == svc.clock.now_ms()
    secret = SecretRepository(svc.client).get(item.id)
    assert secret is not None
    assert secret.expected_details == "Has a green star sticker inside."


def test_public_view_has_no_owner_uid_or_secret(svc: Services) -> None:
    item_id = found_item(svc)
    public = svc.items.get(None, item_id).model_dump(by_alias=True)
    assert "ownerUid" not in public
    assert "expectedDetails" not in public
    assert FINDER.uid not in str(public)


@pytest.mark.parametrize(
    ("changes", "has_secret"),
    [({"type": "lost", "expectedDetails": ""}, False), ({"type": "lost"}, True)],
)
def test_secret_written_for_found_or_non_empty_notes(
    svc: Services, changes: dict[str, Any], has_secret: bool
) -> None:
    item_id = found_item(svc, **changes)
    assert (SecretRepository(svc.client).get(item_id) is not None) is has_secret


def test_create_with_thumbnail_is_refused_until_phase_7(svc: Services) -> None:
    with pytest.raises(ServiceError) as info:
        svc.items.create(FINDER, item_request(thumbnailDataUrl=THUMB, approvalToken="t"), key())
    assert info.value.code is ErrorCode.THUMBNAIL_NOT_APPROVED
    assert ItemRepository(svc.client).newest() == []


def test_missing_item_is_not_found(svc: Services) -> None:
    for item_id in ("nope", "a/b", "__x__"):
        with pytest.raises(ServiceError) as info:
            svc.items.get(None, item_id)
        assert info.value.reason is DenyReason.NOT_FOUND


def test_owner_replaces_editable_fields_only(svc: Services) -> None:
    item_id = found_item(svc)
    before = ItemRepository(svc.client).get(item_id)
    svc.clock.advance(5000)
    public = svc.items.replace(FINDER, item_id, _update())
    assert public.title == "Black Earbuds Case (updated)"
    after = ItemRepository(svc.client).get(item_id)
    assert before is not None
    assert after is not None
    assert (after.owner_uid, after.type, after.created_at, after.owner_name) == (
        before.owner_uid,
        before.type,
        before.created_at,
        before.owner_name,
    )
    assert after.updated_at == before.updated_at + 5000


@pytest.mark.parametrize(
    ("actor", "item_id", "reason"),
    [
        (CLAIMANT, None, DenyReason.FORBIDDEN),
        (FINDER, "missing", DenyReason.NOT_FOUND),
    ],
)
def test_replace_refusals(
    svc: Services, actor: Actor, item_id: str | None, reason: DenyReason
) -> None:
    real_id = found_item(svc)
    with pytest.raises(ServiceError) as info:
        svc.items.replace(actor, item_id or real_id, _update())
    assert info.value.reason is reason
    stored = ItemRepository(svc.client).get(real_id)
    assert stored is not None
    assert stored.title == "Black Wireless Earbuds Case"


def test_returned_item_stays_returned(svc: Services) -> None:
    item_id = found_item(svc)
    svc.items.replace(FINDER, item_id, _update(status="returned"))
    with pytest.raises(ServiceError) as info:
        svc.items.replace(FINDER, item_id, _update(status="active"))
    assert info.value.reason is DenyReason.INVALID_STATE
    # Other fields may still change while it stays returned (P3-3).
    svc.items.replace(FINDER, item_id, _update(status="returned", color="dark grey"))


def test_replace_keeps_stored_thumbnail_and_refuses_new_one(svc: Services) -> None:
    item_id = found_item(svc)
    items = ItemRepository(svc.client)
    stored = items.get(item_id)
    assert stored is not None
    # Simulate an item saved by the original app with a thumbnail.
    svc.client.collection("items").document(item_id).update({"thumbnailDataUrl": THUMB})
    svc.items.replace(FINDER, item_id, _update())
    after = items.get(item_id)
    assert after is not None
    assert after.thumbnail_data_url == THUMB
    with pytest.raises(ServiceError) as info:
        svc.items.replace(FINDER, item_id, _update(thumbnailDataUrl=THUMB, approvalToken="t"))
    assert info.value.code is ErrorCode.THUMBNAIL_NOT_APPROVED


def test_delete_removes_item_and_secret_but_leaves_claims_and_chats(svc: Services) -> None:
    item_id, chat_id = accepted_chat(svc)
    svc.items.delete(FINDER, item_id)
    assert ItemRepository(svc.client).get(item_id) is None
    assert SecretRepository(svc.client).get(item_id) is None
    # D4: same as the original, the claim and chat are left behind (known_issues.md).
    assert ClaimRepository(svc.client).get(chat_id) is not None
    assert svc.chats.get(FINDER, chat_id).item_id == item_id


@pytest.mark.parametrize(
    ("actor", "reason"), [(CLAIMANT, DenyReason.FORBIDDEN), (ATTACKER, DenyReason.FORBIDDEN)]
)
def test_only_owner_deletes(svc: Services, actor: Actor, reason: DenyReason) -> None:
    item_id = found_item(svc)
    with pytest.raises(ServiceError) as info:
        svc.items.delete(actor, item_id)
    assert info.value.reason is reason
    assert ItemRepository(svc.client).get(item_id) is not None
    assert SecretRepository(svc.client).get(item_id) is not None


def test_delete_missing_item_is_not_found(svc: Services) -> None:
    with pytest.raises(ServiceError) as info:
        svc.items.delete(FINDER, "missing")
    assert info.value.reason is DenyReason.NOT_FOUND


def test_secret_is_owner_only(svc: Services) -> None:
    item_id = found_item(svc)
    assert svc.items.get_secret(FINDER, item_id).expected_details.startswith("Has a green")
    svc.clock.advance(10)
    view = svc.items.put_secret(
        FINDER, item_id, ItemSecretUpdateRequest(expected_details="Scratch on the back")
    )
    assert view.expected_details == "Scratch on the back"
    assert svc.items.get_secret(FINDER, item_id).updated_at == svc.clock.now_ms()
    for actor in (CLAIMANT, ATTACKER):
        with pytest.raises(ServiceError) as info:
            svc.items.get_secret(actor, item_id)
        assert info.value.reason is DenyReason.NOT_FOUND
        with pytest.raises(ServiceError) as info:
            svc.items.put_secret(actor, item_id, ItemSecretUpdateRequest(expected_details="x"))
        assert info.value.reason is DenyReason.NOT_FOUND
    assert svc.items.get_secret(FINDER, item_id).expected_details == "Scratch on the back"


def test_list_own_and_search(svc: Services) -> None:
    first = found_item(svc)
    svc.clock.advance(1000)
    second = found_item(svc, type="lost", title="Blue Water Bottle", color="blue")
    svc.clock.advance(1000)
    other = found_item(svc, owner=CLAIMANT, title="Red Umbrella", color="red")
    own = [i.id for i in svc.items.list_own(FINDER).items]
    assert own == [second, first]
    everything = svc.search.list_items(ItemSearchFilters())
    assert [i.id for i in everything.items] == [other, second, first]
    lost = svc.search.list_items(ItemSearchFilters(type=ItemType.LOST))
    assert [i.id for i in lost.items] == [second]
    with pytest.raises(ServiceError) as info:
        svc.items.list_own(None)
    assert info.value.reason is DenyReason.UNAUTHENTICATED


def test_unreadable_documents_are_skipped_or_missing(svc: Services) -> None:
    good = found_item(svc)
    svc.client.collection("items").document("broken").set(
        {"ownerUid": FINDER.uid, "createdAt": svc.clock.now_ms() + 1, "status": "lost-forever"}
    )
    assert [i.id for i in svc.search.list_items(ItemSearchFilters(status="all")).items] == [good]
    assert [i.id for i in svc.items.list_own(FINDER).items] == [good]
    with pytest.raises(ServiceError) as info:
        svc.items.get(None, "broken")
    assert info.value.reason is DenyReason.NOT_FOUND


def test_delete_lost_item_without_secret(svc: Services) -> None:
    """#6: a lost item with no notes has no secret; deleting it still works."""
    item_id = found_item(svc, type="lost", expectedDetails="")
    assert SecretRepository(svc.client).get(item_id) is None
    svc.items.delete(FINDER, item_id)
    assert ItemRepository(svc.client).get(item_id) is None
    assert list(svc.client.collection("itemSecrets").stream()) == []


def test_delete_leaves_a_secret_owned_by_someone_else(svc: Services) -> None:
    item_id = found_item(svc)
    svc.client.collection("itemSecrets").document(item_id).update({"ownerUid": "someone_else"})
    svc.items.delete(FINDER, item_id)
    assert ItemRepository(svc.client).get(item_id) is None
    assert svc.client.collection("itemSecrets").document(item_id).get().exists
