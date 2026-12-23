"""Chats and messages (architecture section 7.1, message polling contract)."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import CurrentActor, IdempotencyKey, ServicesDep
from findback_backend.api.rate_limit import WRITE_LIMITED, AiRateLimit
from findback_backend.api.responses import idempotent_response
from findback_contracts.ai import ScamCheckRequest, ScamCheckResponse
from findback_contracts.chats import (
    ChatListResponse,
    ChatView,
    MessageCreateRequest,
    MessageListResponse,
    MessageView,
)
from findback_contracts.limits import MESSAGES_PAGE_MAX

router = APIRouter(tags=["chats"], route_class=ApiRoute)


@router.get("/chats", response_model=ChatListResponse)
def list_chats(actor: CurrentActor, services: ServicesDep) -> ChatListResponse:
    return services.chats.list(actor)


@router.get("/chats/{chat_id}", response_model=ChatView)
def get_chat(chat_id: str, actor: CurrentActor, services: ServicesDep) -> ChatView:
    return services.chats.get(actor, chat_id)


@router.get("/chats/{chat_id}/messages", response_model=MessageListResponse)
def list_messages(
    chat_id: str,
    actor: CurrentActor,
    services: ServicesDep,
    after: str | None = None,
    limit: int = MESSAGES_PAGE_MAX,
) -> MessageListResponse:
    """``after`` is the previous response's ``nextCursor``; the service checks it and ``limit``."""
    return services.chats.messages(actor, chat_id, after, limit)


@router.post(
    "/chats/{chat_id}/messages",
    status_code=201,
    response_model=MessageView,
    dependencies=WRITE_LIMITED,
)
def send_message(
    chat_id: str,
    request: MessageCreateRequest,
    actor: CurrentActor,
    services: ServicesDep,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    return idempotent_response(services.chats.send(actor, chat_id, request, idempotency_key))


@router.post("/chats/{chat_id}/scam-check", response_model=ScamCheckResponse)
def scam_check(
    chat_id: str,
    actor: CurrentActor,
    services: ServicesDep,
    _limit: AiRateLimit,
    request: ScamCheckRequest | None = None,
) -> ScamCheckResponse:
    """The server loads the messages itself; the client sends at most its consent."""
    consent = request is not None and request.cloud_consent
    return services.safety.scam_check(actor, chat_id, cloud_consent=consent)


@router.post("/chats/{chat_id}/block", response_model=ChatView, dependencies=WRITE_LIMITED)
def block_chat(
    chat_id: str,
    actor: CurrentActor,
    services: ServicesDep,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    return idempotent_response(services.chats.block(actor, chat_id, idempotency_key))


@router.post("/chats/{chat_id}/return", response_model=ChatView, dependencies=WRITE_LIMITED)
def mark_returned(
    chat_id: str,
    actor: CurrentActor,
    services: ServicesDep,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    return idempotent_response(services.chats.mark_returned(actor, chat_id, idempotency_key))
