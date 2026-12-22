"""Who is calling: bearer-token verification and the auth-first route class (P5-1, P5-4).

The app takes an ``ActorVerifier``. The default (Phase 6, P6-3) is
``auth.sessions.SessionVerifier``, which checks every token with Firebase
(``check_revoked=True``). A verifier may raise ``auth.sessions.AuthUnavailableError``
when Firebase Auth cannot answer; that becomes 503, never 401. Tests pass their own
verifier to ``create_app``; test-only verifiers exist only under ``tests/``.

**Authentication before validation.** FastAPI 0.166 reads and decodes the JSON body
*before* it solves dependencies, so malformed JSON would get ``422`` before a plain
``get_actor`` dependency could answer ``401``. ``ApiRoute`` therefore authenticates
first, for every route that depends on ``require_actor``, and only then hands the
request to FastAPI's own handler. An unauthenticated caller learns nothing about
what the endpoint would accept.
"""

from collections.abc import Callable, Coroutine
from typing import Annotated, Any, Protocol

from fastapi import Depends, Request, Response
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool

from findback_backend.api.errors import UNAUTHENTICATED, ApiError
from findback_backend.auth.sessions import AuthUnavailableError
from findback_backend.domain.actor import Actor

ACTOR_STATE = "actor"
BEARER_PREFIX = "bearer "
MAX_TOKEN_LENGTH = 4096  # Firebase session cookies and ID tokens are far shorter


class ActorVerifier(Protocol):
    """Turns a bearer token into an ``Actor``, or ``None`` if the token is not valid.

    Raises ``AuthUnavailableError`` if it cannot decide (an outage, not a refusal).
    """

    def verify(self, token: str) -> Actor | None: ...


class RejectAllVerifier:
    """Accepts no token at all. Used by tests that need an app nobody can sign in to."""

    def verify(self, token: str) -> Actor | None:
        del token
        return None


def _unauthenticated() -> ApiError:
    return ApiError(UNAUTHENTICATED, {"WWW-Authenticate": "Bearer"})


def bearer_token(request: Request) -> str | None:
    """The token of ``Authorization: Bearer <token>``. Cookies are never read (section 5.2)."""
    header = request.headers.get("authorization")
    if header is None or not header.lower().startswith(BEARER_PREFIX):
        return None
    token = header[len(BEARER_PREFIX) :].strip()
    if not token or len(token) > MAX_TOKEN_LENGTH:
        return None
    return token


def verifier_of(request: Request) -> ActorVerifier:
    verifier: ActorVerifier = request.app.state.verifier
    return verifier


async def _verified_actor(request: Request) -> Actor | None:
    """The caller if the token is valid. Stores the actor for this request."""
    existing = getattr(request.state, ACTOR_STATE, None)
    if isinstance(existing, Actor):
        return existing
    token = bearer_token(request)
    if token is None:
        return None
    # The session verifier makes blocking network calls: keep it off the event loop.
    actor = await run_in_threadpool(verifier_of(request).verify, token)
    if not isinstance(actor, Actor):
        return None
    setattr(request.state, ACTOR_STATE, actor)
    return actor


async def authenticate(request: Request) -> Actor:
    """The signed-in caller, or ``ApiError`` 401."""
    actor = await _verified_actor(request)
    if actor is None:
        raise _unauthenticated()
    return actor


async def optional_actor(request: Request) -> Actor | None:
    """The signed-in caller of a public route, or None.

    An invalid token, or one that cannot be checked right now, counts as signed out: a
    public route must not start failing because of it.
    """
    try:
        return await _verified_actor(request)
    except AuthUnavailableError:
        return None


async def require_actor(request: Request) -> Actor:
    """Dependency for signed-in routes. ``ApiRoute`` has already run it before the body."""
    return await authenticate(request)


CurrentActor = Annotated[Actor, Depends(require_actor)]


def requires_actor(dependant: Dependant) -> bool:
    """Whether ``require_actor`` is anywhere in a route's dependency tree."""
    return any(sub.call is require_actor or requires_actor(sub) for sub in dependant.dependencies)


class ApiRoute(APIRoute):
    """Route class for every project router: signed-in routes authenticate first."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()
        if not requires_actor(self.dependant):
            return handler

        async def authenticated_handler(request: Request) -> Response:
            await authenticate(request)
            return await handler(request)

        return authenticated_handler
