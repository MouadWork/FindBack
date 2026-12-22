"""Users and documents copied from the original ``tests/firestore.rules.test.ts``."""

from findback_backend.domain.actor import Actor
from findback_backend.domain.ids import claim_id
from findback_backend.domain.models import (
    Chat,
    ChatMessage,
    Claim,
    Item,
    ItemSecret,
    Notification,
    Report,
)
from findback_contracts.enums import (
    ChatStatus,
    ClaimStatus,
    ItemCategory,
    ItemStatus,
    ItemType,
    NotificationRefType,
    NotificationType,
    ReportTargetType,
)

FINDER_UID = "user_finder"
CLAIMANT_UID = "user_claimant"
ATTACKER_UID = "user_attacker"
NOW = 1_764_370_000_000

FINDER = Actor.create(FINDER_UID, "Amine")
CLAIMANT = Actor.create(CLAIMANT_UID, "Mouad")
ATTACKER = Actor.create(ATTACKER_UID, "Attacker")
ANONYMOUS: Actor | None = None


def found_item(item_id: str = "found1", owner_uid: str = FINDER_UID) -> Item:
    return Item(
        id=item_id,
        owner_uid=owner_uid,
        owner_name="Amine",
        type=ItemType.FOUND,
        title="Black Wireless Earbuds Case",
        category=ItemCategory.ELECTRONICS,
        color="black",
        description="Found near the main science library steps.",
        campus_area="Science Library",
        date="2026-11-28",
        status=ItemStatus.ACTIVE,
        questions=("What sticker is inside the lid?",),
        created_at=NOW,
        updated_at=NOW,
    )


def lost_item(item_id: str = "lost1", owner_uid: str = CLAIMANT_UID) -> Item:
    return Item(
        id=item_id,
        owner_uid=owner_uid,
        owner_name="Mouad",
        type=ItemType.LOST,
        title="Blue Water Bottle",
        category=ItemCategory.OTHER,
        color="blue",
        description="Lost in Building B lecture hall 2.",
        campus_area="Building B",
        date="2026-11-28",
        status=ItemStatus.ACTIVE,
        questions=(),
        created_at=NOW,
        updated_at=NOW,
    )


def secret(item_id: str = "found1", owner_uid: str = FINDER_UID) -> ItemSecret:
    return ItemSecret(
        item_id=item_id,
        owner_uid=owner_uid,
        expected_details="Has a green star sticker inside.",
        updated_at=NOW,
    )


def claim(
    item: Item | None = None,
    claimant_uid: str = CLAIMANT_UID,
    status: ClaimStatus = ClaimStatus.PENDING,
) -> Claim:
    item = item or found_item()
    return Claim(
        id=claim_id(item.id, claimant_uid),
        item_id=item.id,
        item_title=item.title,
        claimant_uid=claimant_uid,
        claimant_name="Mouad",
        finder_uid=item.owner_uid,
        answers=("Green star sticker",) * len(item.questions),
        status=status,
        created_at=NOW + 1000,
        updated_at=NOW + 1000,
    )


def chat(accepted: Claim | None = None, status: ChatStatus = ChatStatus.OPEN) -> Chat:
    accepted = accepted or claim(status=ClaimStatus.ACCEPTED)
    return Chat(
        id=accepted.id,
        claim_id=accepted.id,
        item_id=accepted.item_id,
        item_title=accepted.item_title,
        participants=(accepted.finder_uid, accepted.claimant_uid),
        finder_uid=accepted.finder_uid,
        claimant_uid=accepted.claimant_uid,
        status=status,
        created_at=NOW + 3000,
        updated_at=NOW + 3000,
    )


def message(sender_uid: str = CLAIMANT_UID, text: str = "Hi!") -> ChatMessage:
    return ChatMessage(id="m1", sender_uid=sender_uid, text=text, created_at=NOW + 4000)


def report(reporter_uid: str = CLAIMANT_UID) -> Report:
    return Report(
        id="r1",
        reporter_uid=reporter_uid,
        target_type=ReportTargetType.ITEM,
        target_id="found1",
        reason="Contains personal student ID details",
        created_at=NOW,
    )


def notification(recipient_uid: str = FINDER_UID) -> Notification:
    c = claim()
    return Notification(
        id=f"claim_received__{c.id}",
        recipient_uid=recipient_uid,
        type=NotificationType.CLAIM_RECEIVED,
        ref_type=NotificationRefType.CLAIM,
        ref_id=c.id,
        item_title=c.item_title,
        created_at=NOW,
        updated_at=NOW,
    )
