"""Router registry: which routers exist in which environment, and which routes are public.

Every router must be registered here. The route-inventory architecture test uses
this registry to prove that every route is either declared public or rejects
unauthenticated requests, and that dev-only routers never exist in production.

Public routes are declared by method and path (decision P5-5): ``GET /items`` is
public while ``POST /items`` requires sign-in.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from fastapi import APIRouter, FastAPI

from findback_backend.api.routers import (
    ai,
    auth,
    auth_dev,
    auth_email,
    chats,
    claims,
    diagnostics,
    items,
    matches,
    me,
    notifications,
    ops,
    photos,
    reports,
    search,
)
from findback_backend.settings import EMULATOR_PROFILES, Environment

API_PREFIX = "/api/v1"
ALL_ENVIRONMENTS = frozenset(Environment)


@dataclass(frozen=True)
class RouterSpec:
    """A router, the environments it is mounted in, and its public (no sign-in) routes.

    ``public_routes`` holds ``(method, path)`` pairs, with paths relative to the prefix.
    """

    name: str
    router: APIRouter
    environments: frozenset[Environment]
    public_routes: frozenset[tuple[str, str]] = frozenset()

    def full_public_routes(self) -> frozenset[tuple[str, str]]:
        return frozenset((method, API_PREFIX + path) for method, path in self.public_routes)


ROUTER_SPECS: tuple[RouterSpec, ...] = (
    RouterSpec(
        name="ops",
        router=ops.router,
        environments=ALL_ENVIRONMENTS,
        public_routes=frozenset({("GET", "/health"), ("GET", "/ready")}),
    ),
    RouterSpec(name="me", router=me.router, environments=ALL_ENVIRONMENTS),
    RouterSpec(
        name="items",
        router=items.router,
        environments=ALL_ENVIRONMENTS,
        public_routes=frozenset({("GET", "/items"), ("GET", "/items/{item_id}")}),
    ),
    RouterSpec(name="claims", router=claims.router, environments=ALL_ENVIRONMENTS),
    RouterSpec(name="chats", router=chats.router, environments=ALL_ENVIRONMENTS),
    RouterSpec(name="notifications", router=notifications.router, environments=ALL_ENVIRONMENTS),
    RouterSpec(name="photos", router=photos.router, environments=ALL_ENVIRONMENTS),
    # Public POST requests that change nothing (section 7.1, A2); both are rate limited.
    RouterSpec(
        name="search",
        router=search.router,
        environments=ALL_ENVIRONMENTS,
        public_routes=frozenset({("POST", "/search/intent")}),
    ),
    RouterSpec(
        name="matches",
        router=matches.router,
        environments=ALL_ENVIRONMENTS,
        public_routes=frozenset(
            {("POST", "/items/{item_id}/matches"), ("GET", "/items/{item_id}/matches/simple")}
        ),
    ),
    RouterSpec(
        name="ai",
        router=ai.router,
        environments=ALL_ENVIRONMENTS,
        public_routes=frozenset({("GET", "/ai/features")}),
    ),
    RouterSpec(name="reports", router=reports.router, environments=ALL_ENVIRONMENTS),
    # Google sign-in (section 5.1): public browser navigations, in every environment
    # (D7-6); without an OAuth client (dev) they answer 503 oauth_unavailable.
    # Logout (section 5.4): POST /auth/logout requires sign-in.
    RouterSpec(
        name="auth",
        router=auth.router,
        environments=ALL_ENVIRONMENTS,
        public_routes=frozenset(
            {
                ("GET", "/auth/google/start"),
                ("GET", "/auth/google/callback"),
                # Public, but only with a valid ticket (section 7.1: "P + ticket").
                ("GET", "/auth/logout/complete"),
            }
        ),
    ),
    # Email and password accounts (Firebase Authentication), in every environment.
    RouterSpec(
        name="auth_email",
        router=auth_email.router,
        environments=ALL_ENVIRONMENTS,
        public_routes=frozenset(
            (method, path) for path in auth_email.EMAIL_PATHS for method in ("GET", "POST")
        ),
    ),
    # Fake sign-in (section 5.5) and development diagnostics (D9; sign-in required): mounted
    # with the emulators only, so with a real project these routes do not exist.
    RouterSpec(name="diagnostics", router=diagnostics.router, environments=EMULATOR_PROFILES),
    RouterSpec(
        name="auth_dev",
        router=auth_dev.router,
        environments=EMULATOR_PROFILES,
        public_routes=frozenset({("GET", "/auth/dev/login"), ("POST", "/auth/dev/login")}),
    ),
)


def mounted_specs(specs: Iterable[RouterSpec], env: Environment) -> tuple[RouterSpec, ...]:
    return tuple(spec for spec in specs if env in spec.environments)


def mount_routers(app: FastAPI, specs: Iterable[RouterSpec], env: Environment) -> None:
    """Include only the routers allowed in ``env``. Others are not mounted at all."""
    for spec in mounted_specs(specs, env):
        app.include_router(spec.router, prefix=API_PREFIX)


def public_routes(specs: Iterable[RouterSpec], env: Environment) -> frozenset[tuple[str, str]]:
    """Every ``(method, full path)`` that needs no sign-in in ``env``."""
    routes: set[tuple[str, str]] = set()
    for spec in mounted_specs(specs, env):
        routes |= spec.full_public_routes()
    return frozenset(routes)
