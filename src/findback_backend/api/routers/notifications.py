"""Notifications: own list, unread count and mark as read (architecture section 7.5).

Reading and marking are naturally idempotent, so no idempotency key is needed (7.1).
"""

from fastapi import APIRouter

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import CurrentActor, ServicesDep
from findback_contracts.notifications import (
    NotificationListResponse,
    NotificationView,
    UnreadCountResponse,
)

router = APIRouter(tags=["notifications"], route_class=ApiRoute)


@router.get("/notifications", response_model=NotificationListResponse)
def list_notifications(actor: CurrentActor, services: ServicesDep) -> NotificationListResponse:
    return services.notifications.list(actor)


@router.get("/notifications/unread-count", response_model=UnreadCountResponse)
def unread_count(actor: CurrentActor, services: ServicesDep) -> UnreadCountResponse:
    return services.notifications.unread_count(actor)


@router.post("/notifications/read-all", response_model=UnreadCountResponse)
def mark_all_read(actor: CurrentActor, services: ServicesDep) -> UnreadCountResponse:
    return services.notifications.mark_all_read(actor)


@router.post("/notifications/{notification_id}/read", response_model=NotificationView)
def mark_read(notification_id: str, actor: CurrentActor, services: ServicesDep) -> NotificationView:
    return services.notifications.mark_read(actor, notification_id)
