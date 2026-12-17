"""``docs/api.md`` matches the routes the app really serves (Phase 13, A6).

The route inventory in ``docs/api.md`` (between the ``route-inventory`` markers) is
compared, in every environment, with the routes ``create_app`` registers: method and
path, the environments a route exists in, whether it needs sign-in, whether the AI rate
limit or the write limit applies, whether it takes ``Idempotency-Key`` and its success
status. A route
added, removed or changed without updating the document fails here, and so does a
documented route that does not exist. The error table must list exactly the error codes
of the contracts; a code that is never sent is listed with "—" as its status.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts

from findback_backend.api.actor import requires_actor
from findback_backend.api.deps import IDEMPOTENCY_HEADER
from findback_backend.api.rate_limit import limit_ai_requests, limit_writes
from findback_backend.api.registry import API_PREFIX, ROUTER_SPECS, public_routes
from findback_backend.main import create_app
from findback_backend.settings import EMULATOR_PROFILES, Environment
from findback_contracts.errors import ErrorCode
from tests._factories import settings_for

API_DOC = Path(__file__).resolve().parents[2] / "docs" / "api.md"
START = "<!-- route-inventory:start -->"
END = "<!-- route-inventory:end -->"
COLUMNS = ("Method", "Path", "Env", "Access", "Rate limit", "Write limit", "Key", "Success")
ENVIRONMENTS = {
    "all": frozenset(Environment),
    "dev, test": frozenset(EMULATOR_PROFILES),
}
YES_NO = {"yes": True, "no": False}
ACCESS = {"public": False, "sign-in": True}


@dataclass(frozen=True)
class RouteFacts:
    signed_in: bool
    rate_limited: bool
    write_limited: bool
    idempotency_key: bool
    success: int


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _documented_rows() -> list[list[str]]:
    text = API_DOC.read_text(encoding="utf-8")
    assert text.count(START) == 1, "the route inventory start marker must appear once"
    assert text.count(END) == 1, "the route inventory end marker must appear once"
    table = text.split(START, 1)[1].split(END, 1)[0].strip().splitlines()
    assert tuple(_cells(table[0])) == COLUMNS
    assert set(table[1].replace("|", "").strip()) <= {"-"}
    return [_cells(line) for line in table[2:]]


def _documented(env: Environment) -> dict[tuple[str, str], RouteFacts]:
    routes: dict[tuple[str, str], RouteFacts] = {}
    for row in _documented_rows():
        assert len(row) == len(COLUMNS), row
        method, path, envs, access, rate_limited, write_limited, key, success = row
        assert re.fullmatch(r"`[^`]+`", path), f"path must be in backticks: {path}"
        assert envs in ENVIRONMENTS, envs
        if env not in ENVIRONMENTS[envs]:
            continue
        route = (method, path.strip("`"))
        assert route not in routes, f"documented twice: {route}"
        routes[route] = RouteFacts(
            signed_in=ACCESS[access],
            rate_limited=YES_NO[rate_limited],
            write_limited=YES_NO[write_limited],
            idempotency_key=YES_NO[key],
            success=int(success),
        )
    return routes


def _dependencies(dependant: Dependant) -> Iterator[Dependant]:
    for sub in dependant.dependencies:
        yield sub
        yield from _dependencies(sub)


def _facts(
    route: APIRoute, method: str, path: str, public: frozenset[tuple[str, str]]
) -> RouteFacts:
    dependants = [route.dependant, *_dependencies(route.dependant)]
    signed_in = (method, path) not in public
    # A route that is not declared public must really require sign-in.
    assert requires_actor(route.dependant) is signed_in, (method, path)
    return RouteFacts(
        signed_in=signed_in,
        rate_limited=any(d.call is limit_ai_requests for d in dependants),
        write_limited=any(d.call is limit_writes for d in dependants),
        idempotency_key=any(
            param.alias == IDEMPOTENCY_HEADER for d in dependants for param in d.header_params
        ),
        success=route.status_code or 200,
    )


def _actual(app: FastAPI, env: Environment) -> dict[tuple[str, str], RouteFacts]:
    public = public_routes(ROUTER_SPECS, env)
    routes: dict[tuple[str, str], RouteFacts] = {}
    for context in iter_route_contexts(app.routes):
        route = context.original_route
        if not isinstance(route, APIRoute):
            continue
        assert context.path is not None
        for method in sorted(context.methods or ()):
            routes[(method, context.path)] = _facts(route, method, context.path, public)
    return routes


@pytest.fixture(params=list(Environment), ids=lambda env: env.value)
def env_app(request: pytest.FixtureRequest) -> tuple[Environment, FastAPI]:
    env: Environment = request.param
    if env in EMULATOR_PROFILES:
        request.getfixturevalue("emulator_env")
    return env, create_app(settings_for(env))


def test_the_documented_routes_are_exactly_the_registered_routes(
    env_app: tuple[Environment, FastAPI],
) -> None:
    env, app = env_app
    documented = _documented(env)
    actual = _actual(app, env)
    assert sorted(set(actual) - set(documented)) == [], "registered but not documented"
    assert sorted(set(documented) - set(actual)) == [], "documented but not registered"
    for route, facts in actual.items():
        assert documented[route] == facts, route


def test_every_documented_path_is_under_the_api_prefix() -> None:
    for row in _documented_rows():
        assert row[1].strip("`").startswith(API_PREFIX + "/"), row


def test_the_inventory_has_one_row_per_route() -> None:
    rows = [(row[0], row[1]) for row in _documented_rows()]
    assert len(rows) == len(set(rows))


def test_the_documented_error_codes_are_exactly_the_contract_codes() -> None:
    text = API_DOC.read_text(encoding="utf-8")
    section = text.split("### 1.3 Errors", 1)[1].split("### 1.4", 1)[0]
    documented: set[str] = set()
    for line in section.splitlines():
        if re.match(r"\| (\d{3}|—) \|", line):
            documented |= set(re.findall(r"`([a-z_]+)`", _cells(line)[1]))
    assert documented == {code.value for code in ErrorCode}
