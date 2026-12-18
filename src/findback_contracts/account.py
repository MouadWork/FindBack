"""Account export and deletion contracts (``GET /me/export``, ``POST /me/delete``).

Owner decision Q2, option (c), recorded as amendment AD1 in the decision table of
``docs/architecture.md``: a user can download their own data and delete their account.
Deletion removes what
belongs only to them and anonymises what they share with someone else, so the other
person keeps their side of a conversation.

``DELETED_ACCOUNT_UID`` replaces the user's ID wherever a record is kept. Firebase
generates user IDs of letters and digits only, so it can never equal a real user's ID;
a session that claims it anyway is refused (``auth.sessions.claims_problem``).
"""

from typing import Final, Literal

from pydantic import Field

from findback_contracts.chats import ChatView, MessageView
from findback_contracts.claims import ClaimView
from findback_contracts.common import ReadModel, WriteModel
from findback_contracts.enums import ReportTargetType
from findback_contracts.items import ItemPublic
from findback_contracts.notifications import NotificationView
from findback_contracts.secrets import ItemSecretView

DELETED_ACCOUNT_UID: Final = "deleted-account"
DELETED_ACCOUNT_NAME: Final = "Deleted account"
DELETE_CONFIRMATION: Final = "DELETE"
EXPORT_FORMAT: Final = "findback-account-export"
EXPORT_VERSION: Final = 1


class AccountDeleteRequest(WriteModel):
    """The user types ``DELETE`` exactly; anything else is refused with 422."""

    confirmation: Literal["DELETE"]


class AccountDeleteResponse(ReadModel):
    """What was removed or anonymised, and the single-use ticket that ends the session.

    The frontend sends the ticket to ``GET /auth/logout/complete``, exactly as after a
    sign-out, so the browser's session cookie is cleared.
    """

    ticket: str
    items_deleted: int = 0
    claims_deleted: int = 0
    claims_anonymised: int = 0
    chats_closed: int = 0
    messages_anonymised: int = 0
    notifications_deleted: int = 0
    reports_anonymised: int = 0


class ExportedProfile(ReadModel):
    uid: str
    display_name: str


class ExportedReport(ReadModel):
    """A report the user filed. Reports are otherwise never readable (write-only)."""

    id: str
    target_type: ReportTargetType
    target_id: str
    reason: str = ""
    created_at: int = 0


class ExportedChat(ReadModel):
    """A chat the user takes part in, with only the messages the user sent.

    The other person's messages are their data, not this user's, so they are left out.
    """

    chat: ChatView
    my_messages: list[MessageView] = Field(default_factory=list)


class AccountExport(ReadModel):
    """``GET /me/export``: everything stored about the signed-in user, as JSON."""

    format: Literal["findback-account-export"] = EXPORT_FORMAT
    version: int = EXPORT_VERSION
    exported_at: int
    profile: ExportedProfile
    items: list[ItemPublic] = Field(default_factory=list)
    item_secrets: list[ItemSecretView] = Field(default_factory=list)
    claims_made: list[ClaimView] = Field(default_factory=list)
    chats: list[ExportedChat] = Field(default_factory=list)
    notifications: list[NotificationView] = Field(default_factory=list)
    reports_filed: list[ExportedReport] = Field(default_factory=list)
