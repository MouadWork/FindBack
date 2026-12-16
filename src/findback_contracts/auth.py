"""Authentication response contracts (architecture section 5). The flows arrive in Phase 6."""

from typing import Final

from findback_contracts.common import ReadModel

# The session cookie's name, shared by the backend (which sets it) and the Streamlit
# frontend (which reads it from the browser's request). Production uses the ``__Host-``
# prefix: the browser then accepts the cookie only if it is Secure, has Path=/ and no
# Domain, so no other host or subdomain can set or replace it (section 5.1).
SESSION_COOKIE: Final = "findback_session"
PROD_SESSION_COOKIE: Final = "__Host-findback_session"


class MeResponse(ReadModel):
    """``GET /me``: the signed-in actor. The display name never contains an email address."""

    uid: str
    display_name: str


class LogoutResponse(ReadModel):
    """``POST /auth/logout``: the single-use logout ticket (section 5.4)."""

    ticket: str
