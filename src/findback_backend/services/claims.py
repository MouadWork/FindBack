"""Claim service (architecture section 7.3): submit, list, view, decide.

Ports the original ``submitClaim``, ``listFinderClaims``, ``listClaimantClaims`` and
``decideClaim``. Submitting and deciding run in transactions that re-read the item,
claim and chat and apply the Phase 3 policies. Accepting a claim opens its chat in
the same transaction, together with their notifications (section 7.5).
"""

from dataclasses import replace

from google.cloud import firestore
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.domain.actor import Actor
from findback_backend.domain.clock import Clock
from findback_backend.domain.models import Chat, Claim
from findback_backend.policies.chats import can_open_chat
from findback_backend.policies.claims import (
    can_create_claim,
    can_decide_claim,
    can_list_claims,
    can_view_claim,
)
from findback_backend.policies.decision import Deny, DenyReason
from findback_backend.policies.secrets import can_read_secret
from findback_backend.repositories.chats import ChatRepository
from findback_backend.repositories.claims import ClaimRepository
from findback_backend.repositories.firestore_client import run_transaction
from findback_backend.repositories.idempotency import IdempotencyRepository
from findback_backend.repositories.items import ItemRepository
from findback_backend.repositories.secrets import SecretRepository
from findback_backend.services import idempotency
from findback_backend.services.errors import ServiceError, check
from findback_backend.services.idempotency import IdempotencyService, Idempotent
from findback_backend.services.notifications import NotificationWriter
from findback_contracts.claims import (
    ClaimCreateRequest,
    ClaimDecisionRequest,
    ClaimListResponse,
    ClaimView,
    FinderClaimListResponse,
    FinderClaimView,
)
from findback_contracts.common import CreatedResponse
from findback_contracts.enums import ChatStatus, ClaimDecision, ClaimStatus
from findback_contracts.limits import CLAIM_ITEM_TITLE_MAX

OPERATION_CREATE = "claims.create"
OPERATION_DECIDE = "claims.decide"


def claim_exists_error() -> ServiceError:
    """A fresh error per request (never a shared instance: tracebacks would pile up)."""
    return ServiceError.from_deny(Deny(DenyReason.CLAIM_EXISTS, "claims.create.create_only"))


def chat_exists_error() -> ServiceError:
    return ServiceError.from_deny(Deny(DenyReason.CLAIM_EXISTS, "chats.create.create_only"))


def claim_view(claim: Claim) -> ClaimView:
    """No uids: the caller already knows which side of the claim they are on."""
    return ClaimView(
        id=claim.id,
        item_id=claim.item_id,
        item_title=claim.item_title,
        claimant_name=claim.claimant_name,
        answers=list(claim.answers),
        status=claim.status,
        created_at=claim.created_at,
        updated_at=claim.updated_at,
    )


class ClaimService:
    def __init__(self, client: firestore.Client, clock: Clock) -> None:
        self._client = client
        self._clock = clock
        self._items = ItemRepository(client)
        self._secrets = SecretRepository(client)
        self._claims = ClaimRepository(client)
        self._chats = ChatRepository(client)
        self._idempotency = IdempotencyService(IdempotencyRepository(client))
        self._notify = NotificationWriter(client)

    def submit(
        self,
        actor: Actor,
        item_id: str,
        request: ClaimCreateRequest,
        idempotency_key: str | None,
    ) -> Idempotent[CreatedResponse]:
        """``POST /items/{id}/claims``: create-only ``{itemId}_{uid}``."""
        scope = idempotency.scope(
            actor, OPERATION_CREATE, idempotency_key, request, {"itemId": item_id}
        )
        now = self._clock.now_ms()
        claim_id = f"{item_id}_{actor.uid}"

        def work(tx: Transaction) -> Idempotent[CreatedResponse]:
            started = self._idempotency.begin(tx, scope, now, CreatedResponse)
            if isinstance(started, Idempotent):
                return started
            item = self._items.get(item_id, tx)
            existing = self._claims.get(claim_id, tx)
            proposed = Claim(
                id=claim_id,
                item_id=item_id,
                item_title=item.title[:CLAIM_ITEM_TITLE_MAX] if item else "",
                claimant_uid=actor.uid,
                claimant_name=actor.display_name,
                finder_uid=item.owner_uid if item else "",
                answers=tuple(request.answers),
                status=ClaimStatus.PENDING,
                created_at=now,
                updated_at=now,
            )
            check(can_create_claim(actor, item, proposed, existing))
            self._claims.create(tx, proposed)
            self._notify.claim_received(tx, proposed, now)
            result = Idempotent(CreatedResponse(id=claim_id), status_code=201)
            return self._idempotency.finish(tx, started, now, result, claim_id)

        # An unreadable stored claim reads as missing; the create-only write then
        # fails at commit and is reported as claim_exists.
        return run_transaction(self._client, work, on_already_exists=claim_exists_error)

    def list_as_claimant(self, actor: Actor | None) -> ClaimListResponse:
        check(can_list_claims(actor))
        assert actor is not None  # noqa: S101 (narrowed by the policy)
        return ClaimListResponse(
            claims=[claim_view(c) for c in self._claims.by_claimant(actor.uid)]
        )

    def list_as_finder(self, actor: Actor | None) -> FinderClaimListResponse:
        """The finder's view adds their private notes for each item, for comparison."""
        check(can_list_claims(actor))
        assert actor is not None  # noqa: S101 (narrowed by the policy)
        notes: dict[str, str] = {}
        views = []
        for claim in self._claims.by_finder(actor.uid):
            if claim.item_id not in notes:
                secret = self._secrets.get(claim.item_id)
                allowed = secret is not None and bool(can_read_secret(actor, secret))
                notes[claim.item_id] = secret.expected_details if secret and allowed else ""
            views.append(
                FinderClaimView(
                    **claim_view(claim).model_dump(), expected_details=notes[claim.item_id]
                )
            )
        return FinderClaimListResponse(claims=views)

    def get(self, actor: Actor | None, claim_id: str) -> ClaimView:
        claim = self._claims.get(claim_id)
        check(can_view_claim(actor, claim))
        assert claim is not None  # noqa: S101 (narrowed by the policy)
        return claim_view(claim)

    def decide(
        self,
        actor: Actor,
        claim_id: str,
        request: ClaimDecisionRequest,
        idempotency_key: str | None,
    ) -> Idempotent[ClaimView]:
        """``POST /claims/{id}/decision``: accepting also opens the chat (same transaction)."""
        scope = idempotency.scope(
            actor, OPERATION_DECIDE, idempotency_key, request, {"claimId": claim_id}
        )
        now = self._clock.now_ms()
        status = ClaimStatus(request.decision.value)

        def work(tx: Transaction) -> Idempotent[ClaimView]:
            started = self._idempotency.begin(tx, scope, now, ClaimView)
            if isinstance(started, Idempotent):
                return started
            current = self._claims.get(claim_id, tx)
            existing_chat = self._chats.get(claim_id, tx)
            base = current if current is not None else _missing(claim_id)
            decided = replace(base, status=status, updated_at=now)
            check(can_decide_claim(actor, current, decided))
            chat = None
            if request.decision is ClaimDecision.ACCEPTED:
                chat = Chat(
                    id=decided.id,
                    claim_id=decided.id,
                    item_id=decided.item_id,
                    item_title=decided.item_title,
                    participants=(decided.finder_uid, decided.claimant_uid),
                    finder_uid=decided.finder_uid,
                    claimant_uid=decided.claimant_uid,
                    status=ChatStatus.OPEN,
                    created_at=now,
                    updated_at=now,
                )
                check(can_open_chat(actor, decided, chat, existing_chat))
            self._claims.set_status(tx, decided.id, decided.status, now)
            if chat is not None:
                self._chats.create(tx, chat)
            self._notify.claim_decided(tx, decided, now)
            result = Idempotent(claim_view(decided), status_code=200)
            return self._idempotency.finish(tx, started, now, result, decided.id)

        return run_transaction(self._client, work, on_already_exists=chat_exists_error)


def _missing(claim_id: str) -> Claim:
    """A stand-in, used only so the policy can report a missing claim."""
    return Claim(claim_id, "", "", "", "", "", (), ClaimStatus.PENDING, 0, 0)
