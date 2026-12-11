"""Authentication response contracts (architecture section 5). The flows arrive in Phase 6."""

from findback_contracts.common import ReadModel


class MeResponse(ReadModel):
    """``GET /me``: the signed-in actor. The display name never contains an email address."""

    uid: str
    display_name: str


class LogoutResponse(ReadModel):
    """``POST /auth/logout``: the single-use logout ticket (section 5.4)."""

    ticket: str
