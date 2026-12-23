"""Item service (architecture section 7.3): create, read, replace, delete, secrets.

Ports the original ``createItemPost``, ``updateItemPost``, ``deleteItemPost``,
``getItemById``, ``getItemSecret`` and ``listItemsByOwner``, with every write checked
by the Phase 3 policies against state re-read inside a transaction.

Thumbnails (architecture section 8.4): create and replace accept one only with the
approval token issued for exactly that image and user, otherwise they refuse with
``thumbnail_not_approved``. A replace without a thumbnail keeps the stored one, as in
the original.

The chosen object (2026-12-23): a post is about one object, so the item stores which part
of the photo the owner chose. When that is a detected object, the server detects it again on
exactly the approved image and stores only that one: other objects on the photo, and people,
are never stored. Nothing a client sends is used as a detection. A replace without a
thumbnail keeps the stored choice and detection; a new thumbnail replaces both. Detection
never changes any field the user set.
"""

from dataclasses import replace

from google.cloud import firestore
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.domain.actor import Actor
from findback_backend.domain.clock import Clock
from findback_backend.domain.models import Item, ItemSecret
from findback_backend.imaging.decode import InvalidImageError, decode_photo
from findback_backend.policies.decision import DenyReason
from findback_backend.policies.items import (
    can_create_item,
    can_delete_item,
    can_list_own_items,
    can_read_item,
    can_update_item,
)
from findback_backend.policies.secrets import (
    can_delete_secret,
    can_read_secret,
    can_write_secret,
)
from findback_backend.repositories.firestore_client import run_transaction
from findback_backend.repositories.idempotency import IdempotencyRepository
from findback_backend.repositories.items import ItemRepository
from findback_backend.repositories.secrets import SecretRepository
from findback_backend.security.photo_tokens import InvalidPhotoTokenError, verify_approval
from findback_backend.security.tokens import TokenSigner
from findback_backend.services import idempotency
from findback_backend.services.errors import ServiceError, check
from findback_backend.services.idempotency import IdempotencyService, Idempotent
from findback_backend.vision.base import ObjectDetector
from findback_backend.vision.chosen import is_object_label, only_chosen
from findback_backend.vision.null import NullDetector, NullReason
from findback_contracts.common import CreatedResponse
from findback_contracts.detections import DetectionResult
from findback_contracts.enums import ItemCategory, ItemStatus, ItemType
from findback_contracts.errors import ErrorCode
from findback_contracts.items import (
    ChosenObjectView,
    ItemCreateRequest,
    ItemListResponse,
    ItemPublic,
    ItemUpdateRequest,
)
from findback_contracts.secrets import ItemSecretUpdateRequest, ItemSecretView

OPERATION_CREATE = "items.create"


def item_public(item: Item) -> ItemPublic:
    """The public view: never the owner's uid (P2-6) and never the secret."""
    return ItemPublic(
        id=item.id,
        owner_name=item.owner_name,
        type=item.type,
        title=item.title,
        category=item.category,
        color=item.color,
        description=item.description,
        campus_area=item.campus_area,
        date=item.date,
        status=item.status,
        questions=list(item.questions),
        thumbnail_data_url=item.thumbnail_data_url,
        chosen_object=item.chosen_object,
        detection=item.detection,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


class ItemService:
    def __init__(
        self,
        client: firestore.Client,
        clock: Clock,
        signer: TokenSigner,
        detector: ObjectDetector | None = None,
    ) -> None:
        self._client = client
        self._clock = clock
        self._signer = signer
        self._detector = detector or NullDetector(NullReason.DISABLED)
        self._items = ItemRepository(client)
        self._secrets = SecretRepository(client)
        self._idempotency = IdempotencyService(IdempotencyRepository(client))

    def _check_thumbnail(
        self, actor: Actor, request: ItemCreateRequest | ItemUpdateRequest, rule: str
    ) -> None:
        if request.thumbnail_data_url is None:
            return
        try:
            verify_approval(
                self._signer, request.approval_token, actor.uid, request.thumbnail_data_url
            )
        except InvalidPhotoTokenError:
            raise ServiceError(
                DenyReason.INVALID_REQUEST, rule, ErrorCode.THUMBNAIL_NOT_APPROVED
            ) from None

    def _detect_approved(
        self, actor: Actor, request: ItemCreateRequest | ItemUpdateRequest
    ) -> DetectionResult | None:
        """The chosen object, if the detector finds it on the approved thumbnail.

        Runs only when a detected object was chosen, and only on an image whose approval
        token is valid now; an invalid one is left to ``_check_thumbnail`` (which refuses
        it, or lets an idempotent replay through).
        """
        chosen = request.chosen_object
        if request.thumbnail_data_url is None or chosen is None or chosen.label is None:
            return None
        try:
            jpeg = verify_approval(
                self._signer, request.approval_token, actor.uid, request.thumbnail_data_url
            )
            image = decode_photo(jpeg)
        except (InvalidPhotoTokenError, InvalidImageError):
            return None
        return only_chosen(self._detector.detect(image), chosen.label, chosen.box)

    def create(
        self, actor: Actor, request: ItemCreateRequest, idempotency_key: str | None
    ) -> Idempotent[CreatedResponse]:
        """``POST /items``: the item and, for found items or non-empty notes, its secret."""
        chosen = _chosen(request, "items.create.chosen_label")
        scope = idempotency.scope(actor, OPERATION_CREATE, idempotency_key, request, {})
        now = self._clock.now_ms()
        item = Item(
            id=self._items.new_id(),
            owner_uid=actor.uid,
            owner_name=actor.display_name,
            type=request.type,
            title=request.title,
            category=request.category,
            color=request.color,
            description=request.description,
            campus_area=request.campus_area,
            date=request.date,
            status=ItemStatus.ACTIVE,
            questions=tuple(request.questions),
            thumbnail_data_url=request.thumbnail_data_url,
            created_at=now,
            updated_at=now,
            chosen_object=chosen,
            detection=self._detect_approved(actor, request),
        )
        secret = None
        if item.type is ItemType.FOUND or request.expected_details:
            secret = ItemSecret(item.id, actor.uid, request.expected_details, now)
        check(can_create_item(actor, item))
        if secret is not None:
            check(can_write_secret(actor, item, secret))

        def work(tx: Transaction) -> Idempotent[CreatedResponse]:
            started = self._idempotency.begin(tx, scope, now, CreatedResponse)
            if isinstance(started, Idempotent):
                return started
            # After the replay: a retry gets its stored answer even once its token expired.
            self._check_thumbnail(actor, request, "items.create.thumbnail_approved")
            self._items.create(tx, item)
            if secret is not None:
                self._secrets.put(tx, secret)
            result = Idempotent(CreatedResponse(id=item.id), status_code=201)
            return self._idempotency.finish(tx, started, now, result, item.id)

        return run_transaction(self._client, work)

    def get(self, actor: Actor | None, item_id: str) -> ItemPublic:
        item = self._items.get(item_id)
        check(can_read_item(actor, item))
        assert item is not None  # noqa: S101 (narrowed by the policy)
        return item_public(item)

    def list_own(self, actor: Actor | None) -> ItemListResponse:
        """``GET /me/items``."""
        check(can_list_own_items(actor))
        assert actor is not None  # noqa: S101 (narrowed by the policy)
        return ItemListResponse(items=[item_public(i) for i in self._items.by_owner(actor.uid)])

    def replace(self, actor: Actor, item_id: str, request: ItemUpdateRequest) -> ItemPublic:
        """``PUT /items/{id}``: full replace of editable fields (original ``updateItemPost``)."""
        self._check_thumbnail(actor, request, "items.update.thumbnail_approved")
        chosen = _chosen(request, "items.update.chosen_label")
        detection = self._detect_approved(actor, request)
        now = self._clock.now_ms()

        def work(tx: Transaction) -> Item:
            current = self._items.get(item_id, tx)
            base = current if current is not None else _placeholder(item_id)
            proposed = replace(
                base,
                title=request.title,
                category=request.category,
                color=request.color,
                description=request.description,
                campus_area=request.campus_area,
                date=request.date,
                status=request.status,
                questions=tuple(request.questions),
                thumbnail_data_url=request.thumbnail_data_url or base.thumbnail_data_url,
                chosen_object=chosen if request.thumbnail_data_url else base.chosen_object,
                detection=detection if request.thumbnail_data_url else base.detection,
                updated_at=now,
            )
            check(can_update_item(actor, current, proposed))
            self._items.replace(tx, proposed)
            return proposed

        return item_public(run_transaction(self._client, work))

    def delete(self, actor: Actor, item_id: str) -> None:
        """``DELETE /items/{id}``: item and secret. Claims and chats stay (D4, known issue)."""

        def work(tx: Transaction) -> None:
            current = self._items.get(item_id, tx)
            secret = self._secrets.get(item_id, tx)
            check(can_delete_item(actor, current))
            self._items.delete(tx, item_id)
            # The original ignored a failed secret delete; a secret owned by someone
            # else (never written by this app) is likewise left alone.
            if secret is not None and can_delete_secret(actor, secret):
                self._secrets.delete(tx, item_id)

        run_transaction(self._client, work)

    def get_secret(self, actor: Actor | None, item_id: str) -> ItemSecretView:
        secret = self._secrets.get(item_id)
        check(can_read_secret(actor, secret))
        assert secret is not None  # noqa: S101 (narrowed by the policy)
        return ItemSecretView(
            item_id=secret.item_id,
            expected_details=secret.expected_details,
            updated_at=secret.updated_at,
        )

    def put_secret(
        self, actor: Actor, item_id: str, request: ItemSecretUpdateRequest
    ) -> ItemSecretView:
        """``PUT /items/{id}/secret`` (owner only; others get not found)."""
        now = self._clock.now_ms()
        proposed = ItemSecret(item_id, actor.uid, request.expected_details, now)

        def work(tx: Transaction) -> None:
            item = self._items.get(item_id, tx)
            check(can_write_secret(actor, item, proposed))
            self._secrets.put(tx, proposed)

        run_transaction(self._client, work)
        return ItemSecretView(
            item_id=proposed.item_id,
            expected_details=proposed.expected_details,
            updated_at=proposed.updated_at,
        )


def _chosen(request: ItemCreateRequest | ItemUpdateRequest, rule: str) -> ChosenObjectView | None:
    """The owner's choice to store. A label the detector cannot report is refused."""
    chosen = request.chosen_object
    if chosen is None:
        return None
    if chosen.label is not None and not is_object_label(chosen.label):
        raise ServiceError(DenyReason.INVALID_REQUEST, rule, ErrorCode.VALIDATION_FAILED)
    return ChosenObjectView(label=chosen.label, box=chosen.box)


def _placeholder(item_id: str) -> Item:
    """A stand-in proposal, used only so the policy can report a missing item."""
    return Item(
        id=item_id,
        owner_uid="",
        owner_name="",
        type=ItemType.LOST,
        title="",
        category=ItemCategory.OTHER,
        color="",
        description="",
        campus_area="",
        date="",
        status=ItemStatus.ACTIVE,
        questions=(),
        created_at=0,
        updated_at=0,
    )
