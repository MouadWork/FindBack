"""Router registry: which routers exist in which environment, and which paths are public.

Every router must be registered here. The route-inventory architecture test uses
this registry to prove that every route is either declared public or rejects
unauthenticated requests, and that dev-only routers never exist in production.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from fastapi import APIRouter, FastAPI

from findback_backend.api.routers import ops
from findback_backend.settings import Environment

API_PREFIX = "/api/v1"
ALL_ENVIRONMENTS = frozenset(Environment)


@dataclass(frozen=True)
class RouterSpec:
    """A router, the environments it is mounted in, and its public (no sign-in) paths."""

    name: str
    router: APIRouter
    environments: frozenset[Environment]
    public_paths: frozenset[str] = frozenset()

    def full_public_paths(self) -> frozenset[str]:
        return frozenset(API_PREFIX + path for path in self.public_paths)


ROUTER_SPECS: tuple[RouterSpec, ...] = (
    RouterSpec(
        name="ops",
        router=ops.router,
        environments=ALL_ENVIRONMENTS,
        public_paths=frozenset({"/health"}),
    ),
)


def mounted_specs(specs: Iterable[RouterSpec], env: Environment) -> tuple[RouterSpec, ...]:
    return tuple(spec for spec in specs if env in spec.environments)


def mount_routers(app: FastAPI, specs: Iterable[RouterSpec], env: Environment) -> None:
    """Include only the routers allowed in ``env``. Others are not mounted at all."""
    for spec in mounted_specs(specs, env):
        app.include_router(spec.router, prefix=API_PREFIX)


def public_paths(specs: Iterable[RouterSpec], env: Environment) -> frozenset[str]:
    paths: set[str] = set()
    for spec in mounted_specs(specs, env):
        paths |= spec.full_public_paths()
    return frozenset(paths)
