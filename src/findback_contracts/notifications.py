"""Notification contracts (architecture section 7.5, D8).

A notification never carries claim answers, secrets, message text, the other
person's name or contact details. Only the fields below exist.
"""

from pydantic import Field

from findback_contracts.common import ReadModel
from findback_contracts.enums import NotificationRefType, NotificationType


class NotificationView(ReadModel):
    id: str
    type: NotificationType
    ref_type: NotificationRefType
    ref_id: str
    item_title: str = ""
    created_at: int = 0
    updated_at: int = 0
    read: bool = False


class NotificationListResponse(ReadModel):
    notifications: list[NotificationView] = Field(default_factory=list)


class UnreadCountResponse(ReadModel):
    count: int = 0
